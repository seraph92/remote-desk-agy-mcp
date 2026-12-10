# remote-desk-agy-mcp

[English](README.md) | **한국어**

**Antigravity Remote 환경에서 현재 데스크톱 화면을 사이드 패널(`+` 메뉴)과 사이드바에 실시간으로 공유하고, 마우스·키보드로 원격 제어할 수 있는 MCP App 플러그인입니다.**

---

## 왜 만들었나요?

일반적으로 Antigravity Remote만으로도 대부분의 개발 작업은 충분하지만, GUI 설정이나 브라우저·앱 테스트 등 **원격 화면을 직접 보고 제어해야 하는 상황**이 필연적으로 발생합니다. 그러나 방화벽이나 보안 정책으로 인해 RDP·VNC 같은 별도의 화면 제어 프로토콜 및 포트가 차단되어 사용할 수 없는 경우가 많습니다.

**`remote-desk-agy-mcp`**는 이러한 환경에서도 **추가 포트 개방 없이 Antigravity Remote의 기존 MCP 채널만으로 화면을 직접 컨트롤**할 수 있고, 프레임 중복 제거·WebP 압축·유휴 시 통신 중단을 통해 **실제 네트워크 사용률은 최소화**할 수 있도록 개발되었습니다.

---

## Demo

![Screen Share Demo](docs/images/demo.png)

---

## 주요 기능

- **Antigravity 패널 통합**: 오른쪽 보조 패널 `+` 메뉴(`aux_pane`) 및 왼쪽 사이드바(`global`) 지원
- **크로스 플랫폼 지원**:
  - **화면 캡처**: `mss` + `Pillow` (Linux X11, Windows, macOS)
  - **마우스·키보드 제어**: Linux (`python-xlib` XTEST), Windows (`ctypes` `SendInput`), macOS (`Quartz` `CGEvent`)
- **트래픽 최적화**:
  - `blake2b` 프레임 해시 비교로 정지 화면 전송 생략 (`0 B`)
  - WebP 압축 및 유휴 시 적응형 폴링 백오프
  - 입력 직후 `75 ms` 빠른 갱신으로 조작 반응성 확보
- **미사용 시 통신 완전 중단**: 패널을 닫거나 다른 탭으로 이동하면 모든 폴링과 RPC 호출을 즉시 중단
- **텍스트 입력 및 특수 키**: `Type`으로 키보드 배열과 상관없이 텍스트 입력(한글 지원), `Keys…`로 호스트가 가로채는 `Alt+Tab` 같은 조합 키 전송
- **클립보드 양방향 동기화**: `Ctrl/Cmd+V`로 로컬 클립보드를 원격에 붙여넣고, 원격에서 `Ctrl/Cmd+C`(또는 **Clip ⇣**)로 복사한 내용을 로컬 클립보드로 가져옴
- **AI 대화 연동**: `Attach`(다음 메시지에 현재 화면 첨부) 및 `Ask AI`(현재 화면 분석 요청) 지원

---

## 빠른 시작

1. **저장소 복제 및 가상환경 설치**
   ```bash
   git clone https://github.com/seraph92/remote-desk-agy-mcp.git
   cd remote-desk-agy-mcp
   uv venv .venv
   uv pip install --python .venv/bin/python -e .
   ```
   *(Windows: `.venv\Scripts\python.exe` 사용 — 자세한 내용은 [설치 가이드](docs/ko/installation.md) 참고)*

2. **Antigravity 플러그인 등록**
   ```bash
   .venv/bin/python scripts/install_plugin.py
   ```
   `~/.gemini/config/plugins/screen-share/` 아래에 `plugin.json`, `mcp_config.json`, `bin/screen-share-server`가 생성됩니다. 옵션과 수동 설정 방법은 [설치 가이드](docs/ko/installation.md)를 확인하세요.

3. **실행**
   Antigravity 오른쪽 보조 패널의 **`+` 메뉴** 또는 왼쪽 **사이드바**에서 **Screen Share**를 선택합니다.

---

## macOS 권한 설정 안내

macOS에서는 TCC(Transparency, Consent, and Control) 보안 정책 때문에 아래 두 가지 권한을 허용하지 않으면 화면이 검게(배경화면만) 나오거나 마우스·키보드 제어가 동작하지 않습니다.

1. **화면 및 시스템 오디오 기록 (Screen Recording)** — `mss` 화면 캡처에 필요
   - **시스템 설정 > 개인정보 보호 및 보안 > 화면 및 시스템 오디오 기록**에서 **Antigravity**(또는 실행에 사용하는 터미널/Python)를 허용합니다.
2. **손쉬운 사용 (Accessibility)** — `Quartz`(`CGEvent`) 마우스·키보드 제어에 필요
   - **시스템 설정 > 개인정보 보호 및 보안 > 손쉬운 사용**에서 **Antigravity**(또는 실행에 사용하는 터미널/Python)를 허용합니다.

> **주의사항**
> - 권한을 켠 뒤에는 **Antigravity(및 MCP 서버)를 완전히 종료 후 재시작**해야 권한이 적용됩니다.
> - **macOS로 Remote SSH 접속**해 사용하는 경우, 비대화형 SSH 세션에서는 macOS 권한 허용 팝업이 뜨지 않거나 TCC 권한이 제한될 수 있습니다. 반드시 macOS 로컬 GUI 세션에서 먼저 해당 앱/바이너리에 권한을 부여한 뒤 사용하세요.

---

## 문서 목록

- [설치 가이드 (Linux / Windows / macOS)](docs/ko/installation.md)
- [사용자 매뉴얼](docs/ko/user-manual.md)
- [아키텍처 및 설계 문서](docs/ko/architecture.md)
- [보안 및 공개 전 검토 가이드](docs/ko/security.md)

---

## 보안 요약

- **AI 모델의 OS 제어 차단**: `send_input`, `capture_frame` 툴은 `visibility: ["app"]`으로 제한되어 있어 **UI를 사용하는 사람만** 호출할 수 있으며, AI 에이전트가 임의로 마우스·키보드를 조작할 수 없습니다. `SCREEN_SHARE_READONLY=1`을 설정하면 서버에서도 입력을 차단합니다.
- **무외부 포트 / 격리된 iframe**: 별도 HTTP/WebSocket 서버를 열지 않고 `stdio` MCP 채널만 사용하며, UI([app.html](app.html))는 Antigravity의 `default-src 'none'` CSP 격리 환경에서 실행됩니다.
- **화면 노출 주의**: `capture_screenshot` 툴(`visibility: ["model"]`)은 AI가 현재 화면을 읽을 수 있도록 허용하므로, 화면에 민감한 비밀번호나 토큰이 노출되지 않도록 주의하세요. `SCREEN_SHARE_DISABLE_MODEL_CAPTURE=1`로 이 툴을 아예 제거할 수 있습니다.

자세한 내용은 [보안 문서](docs/ko/security.md)를 참고하세요.
