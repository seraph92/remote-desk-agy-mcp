import build_html


def test_render_inlines_sdk_and_version():
    html = build_html.render()
    assert "window.__McpExtApps=" in html
    assert "<!-- EXT_APPS_SDK -->" not in html
    assert build_html.VERSION_MARKER not in html
    assert f"'{build_html.project_version()}'" in html


def test_committed_app_html_is_up_to_date():
    assert build_html.check(), "app.html is stale; run `python build_html.py`"
