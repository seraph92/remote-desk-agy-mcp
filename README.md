# remote-desk-agy-mcp

**Antigravity Remote 환경에서 현재 데스크톱 화면을 사이드 패널(`+` 메뉴)과 사이드바에 실시간으로 공유하고, 마우스·키보드로 원격 제어할 수 있는 MCP App 플러그인입니다.**

*Open File*, *Terminal*과 같은 Antigravity 보조 패널에 통합되어 별도 포트 개방이나 VNC 클라이언트 없이도 원격/로컬 화면을 확인하고 조작할 수 있습니다.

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
   *(Windows: `.venv\Scripts\python.exe` 사용 — 자세한 내용은 [설치 가이드](docs/installation.md) 참고)*

2. **Antigravity 플러그인 등록**
   `~/.gemini/config/plugins/screen-share/` 아래에 `plugin.json`, `mcp_config.json`, `bin/screen-share-server`를 배치합니다. 상세 설정은 [설치 가이드](docs/installation.md)를 확인하세요.

3. **실행**
   Antigravity 오른쪽 보조 패널의 **`+` 메뉴** 또는 왼쪽 **사이드바**에서 **Screen Share**를 선택합니다.

---

## 문서 목록

- [설치 가이드 (Linux / Windows / macOS)](docs/installation.md)
- [사용자 매뉴얼](docs/user-manual.md)
- [아키텍처 및 설계 문서](docs/architecture.md)
- [보안 및 공개 전 검토 가이드](docs/security.md)

---

## 보안 요약

- **AI 모델의 OS 제어 차단**: `send_mouse`, `send_key`, `capture_frame` 툴은 `visibility: ["app"]`으로 제한되어 있어 **UI를 사용하는 사람만** 호출할 수 있으며, AI 에이전트가 임의로 마우스·키보드를 조작할 수 없습니다.
- **무외부 포트 / 격리된 iframe**: 별도 HTTP/WebSocket 서버를 열지 않고 `stdio` MCP 채널만 사용하며, UI([app.html](app.html))는 Antigravity의 `default-src 'none'` CSP 격리 환경에서 실행됩니다.
- **화면 노출 주의**: `capture_screenshot` 툴(`visibility: ["model"]`)은 AI가 현재 화면을 읽을 수 있도록 허용하므로, 화면에 민감한 비밀번호나 토큰이 노출되지 않도록 주의하세요.

자세한 내용은 [보안 문서](docs/security.md)를 참고하세요.
