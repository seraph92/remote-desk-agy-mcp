# Screen Share MCP App — 아키텍처 및 설계 문서

[English](../architecture.md)

## 1. 개요

**Screen Share**는 Antigravity의 오른쪽 보조 패널(`+` 메뉴 / `aux_pane`)과 왼쪽 사이드바(`global`)에서 리눅스 X11 데스크톱 화면을 실시간으로 확인하고, 마우스·키보드 원격 제어 및 AI 대화 연동을 수행할 수 있는 MCP App 플러그인입니다.

### 설계 목표
- **Antigravity 네이티브 통합**: MCP Apps 표준(`@modelcontextprotocol/ext-apps`, SEP-1865)과 `com.google.antigravity/ui` 진입점 메타데이터를 사용해 *Open File*, *Terminal*과 동일한 UI 위치에 자연스럽게 통합합니다.
- **별도 포트 개방 없음**: 모든 프레임 전송과 입력 이벤트가 기존 `stdio` MCP 채널(`app.callServerTool()`)을 통해 전달되므로 추가 HTTP/WebSocket 서버, 포트 포워딩, CSP 예외 설정이 필요 없습니다.
- **전송량 최소화**: `blake2b` 해시 기반 프레임 중복 제거, WebP 압축, 유휴 시 적응형 폴링으로 대역폭을 절감합니다.
- **미사용 시 통신 완전 중단**: 패널이 닫히거나 다른 탭으로 전환되면 모든 폴링과 RPC 호출을 즉시 중단합니다.

---

## 2. 시스템 아키텍처

```mermaid
flowchart LR
    subgraph Host["Antigravity Host"]
        UI["격리된 iframe (app.html)<br/>@modelcontextprotocol/ext-apps"]
        LS["Language Server / MCP Host"]
    end

    subgraph Plugin["MCP 서버 (server.py, stdio)"]
        Tools["MCP 툴 및 리소스"]
        Cap["화면 캡처 엔진 (mss + Pillow)"]
        Input["입력 주입기 (python-xlib XTEST)"]
    end

    subgraph OS["Linux X11 세션 (DISPLAY=:10.0)"]
        X11["X Server / 데스크톱"]
    end

    UI <-->|"postMessage JSON-RPC"| LS
    LS <-->|"stdio MCP (tools/call, resources/read)"| Tools
    Tools --> Cap
    Tools --> Input
    Cap -->|"XShm / GetImage"| X11
    Input -->|"XTest fake_input"| X11
```

---

## 3. MCP 인터페이스 설계

### 3.1 리소스 (Resources)
| URI | MIME 타입 | 용도 |
| --- | --- | --- |
| `ui://screen-share/app.html` | `text/html;profile=mcp-app` | 단일 파일로 번들링된 HTML UI (`prefersBorder: false`). 빠른 UI 개발을 위해 `SCREEN_SHARE_APP_HTML` 환경 변수 오버라이드를 지원합니다. |
| `screen://screen-share/latest.jpg` | `image/jpeg` | 가장 최근에 캡처한 프레임을 JPEG로 반환하며, 채팅 컨텍스트의 `resource_link` 첨부에 사용됩니다. |

### 3.2 툴 및 가시성 (Tools & Visibility)
| 툴 이름 | 가시성 (`visibility`) | 설명 |
| --- | --- | --- |
| `open_screen_share` | `model`, `app` | 진입점 툴(`aux_pane` 및 `global`, 제목 `"Screen Share"`). 빈 인자 `{}` 호출을 지원하며 모니터 목록과 초기 설정을 반환합니다. |
| `list_monitors` | `app` 전용 | 사용 가능한 디스플레이 정보(`id`, `label`, `left`, `top`, `width`, `height`, `isPrimary`)를 반환합니다. |
| `capture_frame` | `app` 전용 | 대상 모니터를 캡처해 `last_hash`와 `blake2b` 해시를 비교하고, 변경이 없으면 `unchanged: true`를, 변경되었으면 WebP(`data:image/webp;base64,...`)를 반환합니다. |
| `send_input` | `app` 전용 | 입력 이벤트 묶음(`mouse`, `wheel`, `key`, `text`, `paste`, `clipboard_set`, `release_all`)을 순서대로 적용합니다. 포인터 좌표는 선택된 모니터 기준 `[0, 1]`로 정규화된 값입니다. `SCREEN_SHARE_READONLY=1`이면 비활성화됩니다. |
| `get_clipboard` | `app` 전용 | 원격 PC의 클립보드를 텍스트로 반환합니다(원격 → 뷰어 동기화). `SCREEN_SHARE_DISABLE_CLIPBOARD=1`이면 비활성화됩니다. |
| `capture_screenshot` | `model` 전용 | AI 어시스턴트가 화면을 직접 확인할 수 있도록 JPEG `ImageContent`를 반환합니다. |

---

## 4. 데이터 전송량 및 반응성 최적화

1. **프레임 중복 제거 (`last_hash`)**:
   - `capture_frame`은 원본 `shot.bgra` 버퍼를 `hashlib.blake2b(..., digest_size=16)`로 해싱합니다.
   - 직전 해시(`last_hash`)와 일치하면 리사이징, WebP 인코딩, Base64 변환을 모두 생략하고 `{"unchanged": true, "hash": ..., "monitor": ..., "timestamp": ...}`(약 80바이트)만 반환합니다.
   - 클라이언트 역시 `unchanged: true` 응답 시 `img.src` 갱신을 건너뜁니다.
2. **고속 WebP 압축**:
   - 화면이 변경된 경우 `max_width`를 초과할 때만 `Image.Resampling.BILINEAR`로 축소한 뒤 Pillow `format="WEBP", method=0`으로 빠르게 인코딩해 JPEG 대비 약 30~40% 작은 크기로 전송합니다.
3. **적응형 폴링 및 입력 직후 즉시 갱신**:
   - 연속 3회 이상 화면 변화가 없으면 폴링 주기를 자동으로 늦춥니다(기본 간격의 최대 `1.75배`, 상한 `1800 ms`).
   - 마우스 클릭, 휠 스크롤, 키 입력 직후에는 백오프를 초기화하고 `75 ms` 뒤 빠른 갱신을 1회 예약해 조작 결과가 즉시 화면에 반영되도록 합니다.
4. **동시 요청 수 제한 준수**:
   - Antigravity는 앱당 동시 `callServerTool` 호출을 최대 4개로 제한합니다. 클라이언트는 캡처 요청과 입력 요청을 각각 최대 1개만 동시에 실행합니다.
   - 입력 이벤트는 FIFO 큐에 쌓였다가 호출당 하나의 `send_input` 묶음으로 전송되므로 **유실되거나 순서가 바뀌지 않습니다**. 호출이 진행 중일 때 연속된 `move`/`drag` 이벤트는 최신 위치로 병합되고 `wheel` 이동량은 합산됩니다. 포인터 이동은 `33 ms` 간격으로 스로틀링합니다.
   - 강제 캡처(Snap, Attach, 프리셋/모니터 변경)는 진행 중인 캡처가 끝나기를 기다린 뒤 새 프레임을 받습니다.

---

## 5. 비활성 및 탭 전환 시 통신 중단

Screen Share를 사용하지 않을 때 불필요한 네트워크/RPC 통신이 발생하지 않도록 다음 메커니즘을 적용했습니다.
- `isViewActive()`가 `document.visibilityState === 'visible'`, `window.innerWidth > 0 && window.innerHeight > 0`, `!state.unloaded` 조건을 모두 검사합니다.
- `visibilitychange`, `document.documentElement`의 `ResizeObserver`, `pagehide` 이벤트가 비활성 상태를 감지하면 즉시 `stopLoop()`를 호출해 모든 `setTimeout` 타이머를 해제하고 상태 표시를 `Hidden`으로 전환합니다.
- 사용자가 다시 Screen Share 탭으로 돌아오면 자동으로 캡처 루프를 재개합니다.
- 패널이 숨겨지거나, 창 포커스를 잃거나, 제어를 끄거나, 모니터를 바꾸면 `release_all`을 보내 그 순간 눌려 있던 키가 원격 PC에 눌린 채로 남지 않게 합니다.

---

## 6. 좌표 매핑 및 크로스 플랫폼 입력 주입

- **입력 주입기 (`send_input`)**: OS별로 분기된 백엔드를 사용합니다.
  - **Linux (X11)**: `Xlib.ext.xtest.fake_input` (`python-xlib`). 현재 키맵에 없는 문자(예: 한글)는 유니코드 keysym을 사용하지 않는 키코드에 잠시 매핑해 입력합니다.
  - **Windows**: `user32.SendInput` (탐색 키는 `KEYEVENTF_EXTENDEDKEY`를 붙인 가상 키, 텍스트는 `KEYEVENTF_UNICODE`, 휠은 `MOUSEEVENTF_WHEEL`/`HWHEEL`)과 `SetCursorPos`
  - **macOS**: `Quartz` `CGEvent`. 수정 키 플래그를 명시적으로 지정(`CGEventSetFlags`)하고, 수정 키 자체는 `kCGEventFlagsChanged`로 보냅니다. 더블클릭은 클릭 상태(click state)를 추적해 인식시키고, 스크롤은 픽셀 단위 이벤트를 사용합니다.
- **좌표**: UI는 `<img id="screenImg">`의 `getBoundingClientRect()`를 기준으로 포인터 위치를 `[0, 1]` 정규화 좌표로 변환합니다. 서버는 mss의 모니터 정보로 이를 절대 좌표로 바꿉니다(`_to_abs`). 그래서 캡처 이미지 크기와 입력 좌표계가 달라도 정확하게 동작합니다(macOS Retina는 2배 픽셀로 캡처되지만 `CGEvent`는 포인트 단위를 사용).
- **키 상태**: 서버는 keydown 때 선택한 물리 키를 기억했다가 keyup에 그대로 사용합니다. 그 사이 수정 키 상태가 바뀌어도 항상 같은 키가 해제됩니다. 단축키(Ctrl/Alt/Cmd + 문자)는 가상 키로, 일반 문자는 유니코드 이벤트로 보내 키보드 배열과 상관없이 입력됩니다.
- **휠**: 브라우저의 픽셀 이동량을 플랫폼별로 변환합니다. X11은 이동량을 누적해 휠 단위(버튼 4~7)로, Windows는 이동량에 비례한 `WHEEL_DELTA`로, macOS는 픽셀 단위 스크롤로 보냅니다. 가로 스크롤도 지원합니다.
- 한 묶음의 이벤트는 모두 `_input_lock` 아래에서 순서대로 적용됩니다.

---

## 7. 클립보드 동기화

- `clipboard.py`가 원격 PC의 텍스트 클립보드를 읽고 씁니다.
  - **Linux (X11)**: python-xlib. 별도 X 연결을 가진 백그라운드 스레드가 `CLIPBOARD`를 소유하고 `SelectionRequest`(`TARGETS`, `UTF8_STRING`, `STRING`, `TEXT`, `text/plain;charset=utf-8`)에 응답합니다. 읽을 때는 `ConvertSelection`을 사용하며, 대용량 전송을 위한 ICCCM `INCR` 프로토콜도 지원합니다.
  - **Windows**: Win32 `OpenClipboard` / `GetClipboardData` / `SetClipboardData`와 `CF_UNICODETEXT` (줄바꿈은 `\r\n`과 상호 변환)
  - **macOS**: UTF-8 로캘로 실행하는 `pbcopy` / `pbpaste`
- **뷰어 → 원격**: UI는 붙여넣기 단축키를 원격으로 보내지 않고 브라우저의 `paste` 이벤트로 텍스트를 받아 `paste` 이벤트 `{text, key}`를 보냅니다. 서버는 원격 클립보드를 설정한 뒤, 그 단축키가 원격 PC의 붙여넣기 키이면 `key`를 누릅니다(수정 키는 이미 눌린 상태). 그렇지 않거나 클립보드 설정에 실패하면 텍스트를 한 글자씩 입력합니다. 300 ms 안에 `paste` 이벤트가 오지 않으면 단축키를 그대로 전달합니다.
- **원격 → 뷰어**: 복사/잘라내기 단축키를 원격으로 보낸 뒤, UI는 입력 큐가 비기를 기다렸다가 `get_clipboard`를 150/350/700 ms 간격으로 확인합니다. 받은 텍스트는 `navigator.clipboard.writeText`로, 안 되면 `copy` 이벤트 방식으로 로컬에 씁니다. 브라우저가 둘 다 막으면 배너를 띄우고, 사용자가 버튼을 클릭할 때 다시 복사를 시도합니다.

---

## 8. 단일 HTML 번들링 및 플러그인 패키징

- **단일 HTML 번들링 (`build_html.py`)**: Antigravity의 기본 CSP(`default-src 'none'`)는 외부 스크립트를 차단합니다. `build_html.py`는 `vendor/ext-apps.js`(`@modelcontextprotocol/ext-apps@2.0.4`) 끝부분의 `export{...}` 구문을 `window.__McpExtApps` 전역 할당으로 치환한 뒤 `ui/index.html` 내부에 인라인하여 `app.html`을 생성합니다.
- **플러그인 디렉터리 (`~/.gemini/config/plugins/screen-share/`)**:
  - `plugin.json`: 플러그인 메타데이터 (`name`, `description`)
  - `mcp_config.json`: `${PLUGIN_ROOT}/bin/screen-share-server` 실행 설정
  - `bin/screen-share-server`: `DISPLAY` 미설정 시 `:10.0` 기본값을 지정하고 `.venv/bin/python server.py`를 `exec`로 실행
