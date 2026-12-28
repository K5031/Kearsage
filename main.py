"""Start Kearsage: a local server shown in a native desktop window (pywebview).

Falls back to a Chromium app window, then to your browser, if no native web view is available.
"""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent
ICON = ROOT / "app" / "static" / "icon.png"
APP_ID = "io.github.k5031.kearsage"  # also the menu entry's file name (install-desktop.sh)


def free_port(preferred=8765):
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(port):
    server = uvicorn.Server(uvicorn.Config("app.server:app", host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    while not server.started:
        if not t.is_alive():
            sys.exit("Server failed to start")
        time.sleep(0.05)
    return server, t


def native_window(url):
    try:  # the window's app ID matches the menu entry, so the taskbar groups it under its pin
        from gi.repository import GLib

        GLib.set_prgname(APP_ID)
        GLib.set_application_name("Kearsage")
    except Exception:  # noqa: BLE001
        pass
    import webview

    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.create_window("Kearsage", url, width=1500, height=950, min_size=(1000, 650), text_select=True)
    webview.start(
        gui="gtk",
        icon=str(ICON) if ICON.exists() else None,
        private_mode=False,
        storage_path=str(Path(os.environ.get("KEARSAGE_DATA", ROOT / "data")) / "webview"),
    )


def chromium_window(url):
    browser = next(
        (
            shutil.which(b)
            for b in ("chromium", "google-chrome-stable", "google-chrome", "microsoft-edge", "brave")
            if shutil.which(b)
        ),
        None,
    )
    if not browser:
        return False
    profile = Path(tempfile.gettempdir()) / "kearsage-window"
    subprocess.run(
        [
            browser,
            f"--app={url}",
            f"--user-data-dir={profile}",
            "--class=Kearsage",
            "--window-size=1500,950",
            "--no-first-run",
            "--no-default-browser-check",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--no-window", action="store_true", help="just run the server")
    ap.add_argument("--browser", action="store_true", help="use a Chromium app window instead of a native one")
    args = ap.parse_args()
    port = args.port or free_port()
    url = f"http://127.0.0.1:{port}"
    server, thread = start_server(port)
    print(f"Kearsage running at {url}")

    try:
        if args.no_window:
            thread.join()
        elif not args.browser:
            try:
                native_window(url)  # blocks until the window is closed
                return
            except Exception as e:  # noqa: BLE001
                print(f"Native window unavailable ({e}); using a browser window instead.")
        if not chromium_window(url):
            webbrowser.open(url)
            print("Press Ctrl+C to quit.")
            thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True


if __name__ == "__main__":
    main()
