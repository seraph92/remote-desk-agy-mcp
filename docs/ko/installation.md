# Screen Share 기본 설치 가이드

[English](../installation.md)

다른 시스템(Linux X11, Windows, macOS)에서 저장소를 복제해 **Screen Share** MCP App 플러그인을 설치하고 실행하는 방법입니다.

---

## 1. 사전 요구 사항

- **OS**: Linux (X11), Windows 10/11, macOS
- **Python**: 3.11 이상 (`python3` / `python`)
- **패키지 관리자**: [`uv`](https://docs.astral.sh/uv/) (권장) 또는 `pip`
- **Antigravity** 설치 완료 상태

---

## 2. 저장소 복제 및 가상환경 구성

```bash
git clone https://github.com/seraph92/remote-desk-agy-mcp.git
cd remote-desk-agy-mcp
```

### Linux / macOS (`uv` 권장)
```bash
uv venv .venv
uv pip install --python .venv/bin/python -e .
```

### Windows (PowerShell)
```powershell
uv venv .venv
uv pip install --python .venv\Scripts\python.exe -e .
```

> `uv`가 없다면 `python -m venv .venv` 후 `.venv/bin/pip install -e .` (Windows: `.venv\Scripts\pip install -e .`)를 실행하세요.  
> `pyproject.toml`의 환경 마커에 따라 Linux에는 `python-xlib`, macOS에는 `pyobjc-framework-Quartz`가 자동 설치되며, Windows는 내장 `ctypes`를 사용하므로 추가 패키지가 필요 없습니다.

---

## 3. Antigravity 플러그인 등록

Antigravity는 사용자 홈의 `.gemini/config/plugins/<플러그인명>/` 디렉터리를 자동으로 인식합니다.

### 자동 설정 (권장)

```bash
.venv/bin/python scripts/install_plugin.py          # Windows: .venv\Scripts\python.exe scripts\install_plugin.py
```

현재 저장소 경로를 가리키는 `plugin.json`, `mcp_config.json`, (Linux/macOS) `bin/screen-share-server`를 생성합니다. 옵션:

- `--readonly`: 서버에서 원격 입력 비활성화 (`SCREEN_SHARE_READONLY=1`)
- `--no-model-capture`: AI에게 `capture_screenshot` 툴을 노출하지 않음 (`SCREEN_SHARE_DISABLE_MODEL_CAPTURE=1`)
- `--no-clipboard`: 클립보드 동기화 비활성화 (`SCREEN_SHARE_DISABLE_CLIPBOARD=1`)
- `--display DISPLAY` (Linux): Antigravity가 `DISPLAY` 없이 서버를 실행할 때 사용할 X 디스플레이. 기본값은 설치 프로그램을 실행한 셸의 `DISPLAY`(예: xrdp 세션의 `:10.0`)이며, 없으면 `:0`
- `--dry-run`: 파일을 쓰지 않고 내용만 출력, `--force`: 기존 파일 덮어쓰기

아래 절은 같은 파일을 수동으로 만드는 방법입니다.

### 3.1 `plugin.json` 작성 (공통)
`~/.gemini/config/plugins/screen-share/plugin.json` (Windows: `%USERPROFILE%\.gemini\config\plugins\screen-share\plugin.json`):
```json
{
  "name": "screen-share",
  "description": "Live local computer screen sharing panel in the Antigravity side pane (+) menu and sidebar."
}
```

### 3.2 Linux / macOS 설정

**`~/.gemini/config/plugins/screen-share/mcp_config.json`**:
```json
{
  "mcpServers": {
    "screen-share": {
      "command": "bash",
      "args": ["${PLUGIN_ROOT}/bin/screen-share-server"]
    }
  }
}
```

**`~/.gemini/config/plugins/screen-share/bin/screen-share-server`** (`/path/to/remote-desk-agy-mcp`를 실제 경로로 변경):
```bash
#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" == "Linux" && -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  export DISPLAY=":0"
fi

exec /path/to/remote-desk-agy-mcp/.venv/bin/python /path/to/remote-desk-agy-mcp/server.py "$@"
```

`DISPLAY` 기본값은 사용 중인 X 디스플레이로 바꾸세요(`echo $DISPLAY`로 확인, xrdp 세션은 보통 `:10.0`).

실행 권한 부여:
```bash
chmod +x ~/.gemini/config/plugins/screen-share/bin/screen-share-server
```

### 3.3 Windows 설정

Windows에서는 `bash` 없이 가상환경의 `python.exe`를 직접 실행합니다. (`C:\\path\\to\\remote-desk-agy-mcp`를 실제 경로로 변경)

**`%USERPROFILE%\.gemini\config\plugins\screen-share\mcp_config.json`**:
```json
{
  "mcpServers": {
    "screen-share": {
      "command": "C:\\path\\to\\remote-desk-agy-mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\remote-desk-agy-mcp\\server.py"]
    }
  }
}
```

---

## 4. macOS 권한 설정 (필수)

macOS에서는 보안 정책상 Antigravity(또는 실행 터미널/Python)에 아래 두 권한을 허용해야 화면 캡처와 마우스·키보드 제어가 동작합니다.

1. **시스템 설정 > 개인정보 보호 및 보안 > 화면 및 시스템 오디오 기록**: Antigravity 허용
2. **시스템 설정 > 개인정보 보호 및 보안 > 손쉬운 사용(Accessibility)**: Antigravity 허용

---

## 5. 동작 확인 및 Antigravity 적용

1. 에이전트 창 상단 **`...` (Additional Options) > MCP Servers**에서 `screen-share_screen-share` 서버를 새로고침(또는 재시작)합니다.
2. 오른쪽 보조 패널의 **`+` 메뉴** 또는 왼쪽 **사이드바**에서 **Screen Share**를 선택해 실행합니다.
