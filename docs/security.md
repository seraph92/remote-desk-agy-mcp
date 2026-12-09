# 보안 검토 및 Public 공개 가이드

이 문서는 `remote-desk-agy-mcp`의 보안 모델, 잠재적 위험 요소, 그리고 저장소를 Public으로 전환하기 전 확인해야 할 사항을 정리합니다.

---

## 1. 보안 아키텍처 요약

### 1.1 툴 가시성(Visibility) 분리
- **`visibility: ["app"]` (앱 UI 전용)**
  - `send_mouse`, `send_key`, `capture_frame`, `list_monitors`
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

---

## 2. 사용 시 보안 권장 사항

1. **보기 전용 모드 활용**: 실수로 원격 화면을 클릭·입력하지 않으려면 툴바의 **`Control: Off`**를 켜서 보기 전용으로 사용하세요.
2. **OS 권한 최소화 (macOS)**: macOS에서는 *화면 기록*과 *손쉬운 사용* 권한을 허용한 앱(Antigravity)이 입력 주입을 수행할 수 있으므로, 신뢰할 수 있는 환경에서만 활성화하세요.
3. **공용 PC 주의**: X11 환경에서는 `DISPLAY` 및 `XAUTHORITY` 접근 권한이 있는 동일 사용자 세션의 화면을 캡처·제어합니다.

---

## 3. Public 저장소 전환 전 체크리스트

- [x] **코드/문서 내 개인 경로·비밀번호·토큰 제거**: API 키, 토큰, 내부 IP, 개인 홈 경로(`/home/<user>/...`)가 포함되지 않았는지 확인 완료 (`docs/user-manual.md`의 로컬 경로 링크 정리 완료).
- [ ] **Git 커밋 이력(Author) 확인**: 과거 커밋 중 `b4aad85`에 `Server Admin <serveradmin@Serverui-Macmini.local>` 작성자 정보가 포함되어 있습니다. 호스트명 노출까지 완전히 제거하려면 Public 전환 전 `git filter-repo` 등으로 커밋 작성자를 정리하는 것을 권장합니다.
- [ ] **라이선스 파일(`LICENSE`) 추가**: 오픈소스로 공개 시 MIT, Apache-2.0 등 원하는 라이선스 파일을 루트에 추가하세요.
