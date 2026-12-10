# 보안 가이드

[English](../security.md)

이 문서는 `remote-desk-agy-mcp`의 보안 모델과 운영 시 권장 사항을 정리합니다.

---

## 1. 보안 아키텍처 요약

### 1.1 툴 가시성(Visibility) 분리
- **`visibility: ["app"]` (앱 UI 전용)**
  - `send_input`, `capture_frame`, `list_monitors`
  - 격리된 MCP App UI(`app.html`)에서만 호출 가능하며, **AI 모델(LLM)의 툴 목록에는 노출되지 않습니다.**
  - 따라서 프롬프트 인젝션 등으로 AI 에이전트가 임의로 호스트의 마우스·키보드를 조작하는 경로가 차단됩니다.
- **`visibility: ["model"]` (AI 모델 전용)**
  - `capture_screenshot`
  - 사용자가 화면 내용을 AI에게 물어볼 때 사용합니다. 화면에 표시된 내용이 이미지로 LLM에 전달되므로, 민감한 자격 증명(비밀번호, API 키 등)이 화면에 떠 있을 때는 사용에 주의해야 합니다.

### 1.2 네트워크 및 CSP 격리
- **외부 포트 미사용**: 별도 HTTP/WebSocket/VNC 포트를 열지 않고, 로컬 `stdio` MCP 파이프만 사용합니다.
- **CSP 준수**: `app.html`은 `@modelcontextprotocol/ext-apps` SDK를 인라인 번들링하여 외부 CDN 스크립트 로드나 외부 네트워크 요청 없이 Antigravity의 기본 CSP(`default-src 'none'`) 아래에서 동작합니다.

### 1.3 유휴 시 통신 중단
- 탭 전환(`visibilitychange`), 창 숨김(`ResizeObserver`), 종료(`pagehide`) 시 모든 캡처 루프를 즉시 중단해 백그라운드에서 의도치 않게 화면이 계속 캡처·전송되는 것을 방지합니다.

### 1.4 서버 측 보안 스위치
툴 공개 범위는 호스트가 적용합니다. 호스트에 의존하지 않는 추가 방어선으로, 서버는 시작할 때 다음 환경변수를 읽습니다(`scripts/install_plugin.py --readonly --no-model-capture`로 설정하거나 실행 스크립트에 직접 지정).

| 변수 | 효과 |
| --- | --- |
| `SCREEN_SHARE_READONLY=1` | `send_input`이 모든 입력을 거부하고, UI에는 **View only**로 표시됩니다. |
| `SCREEN_SHARE_DISABLE_MODEL_CAPTURE=1` | `capture_screenshot` 툴을 등록하지 않아 AI가 화면 캡처를 요청할 수 없습니다. |
| `SCREEN_SHARE_DISABLE_CLIPBOARD=1` | 클립보드 동기화를 끕니다. `get_clipboard`가 거부되고, 붙여넣기는 원격 클립보드를 설정하지 않고 한 글자씩 입력됩니다. |

**클립보드 주의**: `get_clipboard`(앱 전용)는 뷰어가 원격 PC의 클립보드를 읽게 해 줍니다. 원격에서 복사한 비밀번호 등이 포함될 수 있습니다. 보기 전용 모드에서도 읽기는 허용되며(붙여넣기는 차단), 원격 클립보드가 PC 밖으로 나가면 안 되는 환경이라면 `SCREEN_SHARE_DISABLE_CLIPBOARD=1`을 설정하세요.

---

## 2. 사용 시 보안 권장 사항

1. **보기 전용 모드 활용**: 실수로 원격 화면을 클릭·입력하지 않으려면 툴바의 **`Control: Off`**를 켜서 보기 전용으로 사용하세요. 서버 차원에서 강제하려면 `SCREEN_SHARE_READONLY=1`을 설정하세요.
2. **OS 권한 최소화 (macOS)**: macOS에서는 *화면 기록*과 *손쉬운 사용* 권한을 허용한 앱(Antigravity)이 입력 주입을 수행할 수 있으므로, 신뢰할 수 있는 환경에서만 활성화하세요.
3. **공용 PC 주의**: X11 환경에서는 `DISPLAY` 및 `XAUTHORITY` 접근 권한이 있는 동일 사용자 세션의 화면을 캡처·제어합니다.
