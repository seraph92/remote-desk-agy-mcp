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
