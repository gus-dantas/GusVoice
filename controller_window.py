#!/opt/homebrew/opt/python@3.12/bin/python3.12
"""GusVoice — Controller floating window. Detached process, owns its own event loop."""
import os
import sys
import time
import threading
from pathlib import Path

import requests
import webview


DAEMON_URL = "http://127.0.0.1:7319"
CONTROLLER_HTML = str(Path(__file__).parent / "controller.html")


class Api:
    def __init__(self):
        self.window = None

    def close_window(self):
        def _shutdown():
            try:
                import requests as _rq
                _rq.post(f"{DAEMON_URL}/stop", timeout=0.5)
            except Exception:
                pass
            try:
                if self.window:
                    self.window.destroy()
            except Exception:
                pass
        threading.Thread(target=_shutdown, daemon=True).start()


def auto_close(window):
    """Close window 2 seconds after playback ends.
    Waits until playback actually starts before tracking idle time."""
    has_played = False
    idle_ticks = 0
    while True:
        time.sleep(0.5)
        try:
            r = requests.get(f"{DAEMON_URL}/status", timeout=0.5)
            s = r.json()
            playing_now = s.get("playing") or s.get("paused")
            if playing_now:
                has_played = True
                idle_ticks = 0
            elif has_played:
                idle_ticks += 1
                if idle_ticks >= 4:
                    try:
                        window.destroy()
                    except Exception:
                        pass
                    return
        except Exception:
            pass


def main():
    # Optional positional args from speak_selection.py: x y (top-left, global screen coords)
    x = y = None
    if len(sys.argv) >= 3:
        try:
            x, y = int(sys.argv[1]), int(sys.argv[2])
        except ValueError:
            x = y = None

    kwargs = dict(
        title="GusVoice",
        url=CONTROLLER_HTML,
        js_api=Api(),
        width=380, height=160,
        frameless=True,
        on_top=True,
        transparent=False,
        resizable=False,
        easy_drag=True,
        background_color='#FFFFFF',
    )
    if x is not None and y is not None:
        kwargs["x"] = x
        kwargs["y"] = y

    api = kwargs["js_api"]
    window = webview.create_window(**kwargs)
    api.window = window
    threading.Thread(target=auto_close, args=(window,), daemon=True).start()
    webview.start()


if __name__ == "__main__":
    main()
