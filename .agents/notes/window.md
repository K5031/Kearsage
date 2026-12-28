# Window

Kearsage runs as a local FastAPI server with a plain HTML and JavaScript interface, shown
in its own native window with a menu entry.

## A pywebview GTK window over a local server

Status: implemented — the user wanted an app with its own window and menu icon, not a website.

### Problem
The interface is web code, but it should open and close like a desktop app, from the app
menu, without a browser tab.

### Decision
`main.py` starts uvicorn on 127.0.0.1 (port 8765, or a free one) and opens pywebview with the GTK backend
(WebKitGTK from the system). The venv is built on the system Python with system site
packages so it can import `gi`. `install-desktop.sh` writes the menu entry and icon as `io.github.k5031.kearsage`, the app ID `main.py` gives the window, so the taskbar groups the window under its pin. If GTK is
missing, it falls back to a Chromium `--app` window, then to the default browser.

### Alternatives considered
- pywebview's Qt backend: picked first on KDE, failed to import; GTK is forced.
- A browser tab: what the user rejected.
- Electron: a second runtime and a much larger install for the same web interface.

### Consequences
Any web page in a browser can reach a localhost port, so the server answers only requests
whose Host is 127.0.0.1 or localhost and whose Origin, if any, is too (`local_only` in
`app/server.py`). That blocks other sites from spending the key or reading the library,
including by rebinding a domain to 127.0.0.1.

WebKitGTK cannot show PDFs inline, so the reader draws pages with PDF.js
(`app/static/pdfview.js`). Form controls are styled by hand because GTK's native theme
ignores the page's dark colours.

## Front-end libraries bundled

Status: implemented — CDN loads failed in the window and offline.

### Problem
Markdown, maths, diagrams, charts and the PDF viewer come from libraries that loaded
unreliably from CDNs.

### Decision
marked, DOMPurify, KaTeX, Mermaid, Chart.js and PDF.js are copies in `app/static/lib/`.
The app's own static files are served with `Cache-Control: no-cache` so updates show up
without clearing the window's cache.

### Alternatives considered
- CDN links: failed to load in the preview and need a connection.
- A JavaScript build step: nothing here needs bundling beyond copying files.

### Consequences
About 5 MB of vendored files in the repository, updated by hand.
