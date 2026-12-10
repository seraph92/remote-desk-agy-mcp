import json
import sys

import pytest

sys.path.insert(0, "scripts")
import install_plugin  # noqa: E402


def test_install_writes_plugin_files(tmp_path):
    dest = tmp_path / "screen-share"
    assert install_plugin.main(["--dest", str(dest), "--readonly"]) == 0
    assert json.loads((dest / "plugin.json").read_text())["name"] == "screen-share"
    assert "screen-share" in json.loads((dest / "mcp_config.json").read_text())["mcpServers"]
    if sys.platform != "win32":
        launcher = (dest / "bin" / "screen-share-server").read_text()
        assert 'export SCREEN_SHARE_READONLY="1"' in launcher
        assert str(install_plugin.REPO / "server.py") in launcher


def test_install_refuses_to_overwrite_without_force(tmp_path):
    dest = tmp_path / "screen-share"
    dest.mkdir()
    (dest / "plugin.json").write_text("{}")
    assert install_plugin.main(["--dest", str(dest)]) == 1
    assert (dest / "plugin.json").read_text() == "{}"
    assert install_plugin.main(["--dest", str(dest), "--force"]) == 0


@pytest.mark.parametrize("flag", ["--dry-run"])
def test_dry_run_writes_nothing(tmp_path, flag):
    dest = tmp_path / "screen-share"
    assert install_plugin.main(["--dest", str(dest), flag]) == 0
    assert not dest.exists()


def _launcher(dest):
    return (dest / "bin" / "screen-share-server").read_text()


@pytest.mark.skipif(sys.platform == "win32", reason="bash launcher is Linux/macOS only")
def test_launcher_falls_back_to_installer_display(tmp_path, monkeypatch):
    monkeypatch.setenv("DISPLAY", ":10.0")
    dest = tmp_path / "screen-share"
    assert install_plugin.main(["--dest", str(dest)]) == 0
    assert 'export DISPLAY=":10.0"' in _launcher(dest)


@pytest.mark.skipif(sys.platform == "win32", reason="bash launcher is Linux/macOS only")
def test_launcher_display_default_and_override(tmp_path, monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    dest = tmp_path / "a"
    assert install_plugin.main(["--dest", str(dest)]) == 0
    assert 'export DISPLAY=":0"' in _launcher(dest)

    monkeypatch.setenv("DISPLAY", ":10.0")
    dest = tmp_path / "b"
    assert install_plugin.main(["--dest", str(dest), "--display", "localhost:11.0"]) == 0
    assert 'export DISPLAY="localhost:11.0"' in _launcher(dest)


@pytest.mark.parametrize("value", ["$(id)", ':0"; rm -rf ~; "', "", "abc"])
def test_display_rejects_unsafe_values(tmp_path, monkeypatch, value):
    monkeypatch.setenv("DISPLAY", value)
    assert install_plugin.default_display() == ":0"
    with pytest.raises(SystemExit):
        install_plugin.main(["--dest", str(tmp_path / "x"), "--display", value])
