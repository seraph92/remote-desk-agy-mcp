# Third-Party Notices

This repository includes bundled third-party software in `vendor/ext-apps.js` and `app.html`.

---

## @modelcontextprotocol/ext-apps (v2.0.4)

- **Source**: https://github.com/modelcontextprotocol/ext-apps
- **Files**: `vendor/ext-apps.js`, inlined into `app.html`
- **License**: Apache-2.0 / MIT (per upstream licensing transition notice)

```text
The MCP project is undergoing a licensing transition from the MIT License to the
Apache License, Version 2.0 ("Apache-2.0"). All new code and specification
contributions to the project are licensed under Apache-2.0.

Contributions for which relicensing consent has been obtained are licensed under
Apache-2.0. Contributions made by authors who originally licensed their work
under the MIT License and who have not yet granted explicit permission to
relicense remain licensed under the MIT License.

---

MIT License

Copyright (c) 2024-2025 Model Context Protocol a Series of LF Projects, LLC.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

---

Apache License, Version 2.0 (http://www.apache.org/licenses/LICENSE-2.0)
```

---

## Runtime Dependencies (Installed Separately via `pyproject.toml`)

The following packages are not bundled in this repository and are installed by the user's package manager under their respective licenses:

- `mcp` — MIT License
- `mss` — MIT License
- `pillow` — MIT-CMU License
- `python-xlib` (Linux only) — LGPL-2.0-or-later
- `pyobjc-framework-Quartz` (macOS only) — MIT License
