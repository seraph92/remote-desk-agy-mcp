# Screen Share 기본 설치 가이드

다른 시스템(Linux X11 환경)에서 저장소를 복제해 동일하게 **Screen Share** MCP App 플러그인을 설치하고 실행하는 방법입니다.

---

## 1. 사전 요구 사항

- **OS**: Linux (X11 세션, `DISPLAY` 환경 변수 활성화)
- **Python**: 3.11 이상 (`python3`)
- **패키지 관리자**: [`uv`](https://docs.astral.sh/uv/) (권장) 또는 `pip`
- **Antigravity** 설치 완료 상태

---

## 2. 저장소 복제 및 가상환경 구성

```bash
git clone https://github.com/seraph92/ScreenShare.git
cd ScreenShare
```

### `uv` 사용 시 (권장)
```bash
uv venv .venv
uv pip install --python .venv/bin/python mcp mss pillow python-xlib
```

### 표준 `venv` + `pip` 사용 시
```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

> **참고**: `app.html`은 저장소에 이미 빌드되어 포함되어 있습니다. UI(`ui/index.html`)를 수정한 경우에만 아래 명령으로 다시 번들링하세요.
> ```bash
> .venv/bin/python build_html.py
> ```

---

## 3. Antigravity 플러그인 등록

Antigravity는 `~/.gemini/config/plugins/<플러그인명>/` 디렉터리를 자동으로 인식합니다.

### 3.1 플러그인 디렉터리 생성
```bash
mkdir -p ~/.gemini/config/plugins/screen-share/bin
```

### 3.2 `plugin.json` 작성
`~/.gemini/config/plugins/screen-share/plugin.json`:
```json
{
  "name": "screen-share",
  "description": "Live local computer screen sharing panel in the Antigravity side pane (+) menu and sidebar."
}
```

### 3.3 `mcp_config.json` 작성
`~/.gemini/config/plugins/screen-share/mcp_config.json`:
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

### 3.4 실행 스크립트(`bin/screen-share-server`) 작성 및 권한 부여
아래 경로의 `/path/to/ScreenShare`를 실제 저장소를 복제한 경로로 바꿔서 작성합니다.

`~/.gemini/config/plugins/screen-share/bin/screen-share-server`:
```bash
#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  export DISPLAY=":0"
fi

exec /path/to/ScreenShare/.venv/bin/python /path/to/ScreenShare/server.py "$@"
```

실행 권한 부여:
```bash
chmod +x ~/.gemini/config/plugins/screen-share/bin/screen-share-server
```

---

## 4. 동작 확인 및 Antigravity 적용

1. **서버 단독 실행 테스트**:
   ```bash
   ~/.gemini/config/plugins/screen-share/bin/screen-share-server
   ```
   오류 없이 대기 상태가 되면 정상입니다 (`Ctrl+C`로 종료).
2. **Antigravity에서 활성화**:
   - 에이전트 창 상단 **`...` (Additional Options) > MCP Servers**에서 `screen-share_screen-share` 서버를 새로고침(또는 재시작)합니다.
   - 오른쪽 보조 패널의 **`+` 메뉴** 또는 왼쪽 **사이드바**에서 **Screen Share**를 선택해 실행합니다.

---

## 5. OS 지원 현황 (macOS / Windows)

- **현재 지원**: **Linux (X11)** 전용
  - 화면 캡처(`mss`, `Pillow`)와 MCP UI(`app.html`)는 크로스 플랫폼이지만, 마우스·키보드 입력 주입이 `python-xlib`(`XTEST`)에 직접 의존하고 있어 현재 코드 그대로는 macOS·Windows에서 동작하지 않습니다.
- **macOS / Windows 확장이 필요한 경우**:
  - `server.py`의 `Xlib` import를 OS별 분기로 분리하고, Windows(`ctypes` `SendInput`) / macOS(`Quartz` `CGEvent`) 입력 백엔드를 추가하면 동일하게 동작하도록 확장할 수 있습니다. (macOS는 *화면 기록* 및 *손쉬운 사용* 권한 허용 필요)
