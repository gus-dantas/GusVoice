#!/opt/homebrew/opt/python@3.12/bin/python3.12
"""
GusVoice — Selection Launcher.
Triggered by Cmd+Opt+G. Grabs selected text, sends it to the daemon,
then launches the controller window as a detached process.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

import pyperclip
import requests


DAEMON_URL = "http://127.0.0.1:7319"
MAX_TEXT_CHARS = 5000
SCRIPT_DIR = Path(__file__).parent
CONTROLLER_SCRIPT = SCRIPT_DIR / "controller_window.py"


def notify(title: str, msg: str) -> None:
    try:
        subprocess.run(
            ["osascript", "-e", f'display notification "{msg}" with title "{title}"'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2,
        )
    except Exception:
        pass


def daemon_alive() -> bool:
    try:
        r = requests.get(f"{DAEMON_URL}/status", timeout=0.5)
        return r.ok
    except Exception:
        return False


def grab_selection() -> str:
    try:
        prev = pyperclip.paste()
    except Exception:
        prev = ""
    try:
        pyperclip.copy("")
    except Exception:
        pass

    try:
        subprocess.run(
            ["osascript", "-e",
             'tell application "System Events" to keystroke "c" using {command down}'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2,
        )
    except Exception:
        return ""

    time.sleep(0.15)

    try:
        selected = pyperclip.paste()
    except Exception:
        selected = ""

    try:
        if prev:
            time.sleep(0.05)
            pyperclip.copy(prev)
    except Exception:
        pass

    return selected.strip()


def get_frontmost_window_center() -> tuple:
    """Return (x, y) center of the frontmost app window via AppleScript."""
    script = '''tell application "System Events"
        set frontApp to first application process whose frontmost is true
        try
            set frontWin to first window of frontApp
            set {x, y} to position of frontWin
            set {w, h} to size of frontWin
            return (x + (w div 2)) & "," & (y + (h div 2))
        on error
            return "error"
        end try
    end tell'''
    try:
        out = subprocess.check_output(
            ["osascript", "-e", script],
            timeout=2, text=True, stderr=subprocess.DEVNULL,
        ).strip()
        if out and "," in out:
            parts = out.replace(", ", ",").split(",")
            cx, cy = int(parts[0]), int(parts[1])
            return cx, cy
    except Exception:
        pass
    return None, None


def launch_controller() -> None:
    """Spawn controller window as a fully detached process, positioned near frontmost app."""
    cx, cy = get_frontmost_window_center()
    args = ["/opt/homebrew/opt/python@3.12/bin/python3.12", str(CONTROLLER_SCRIPT)]
    if cx is not None:
        # Offset so window appears near the bottom of the frontmost app window
        wx, wy = cx - 190, cy + 100
        args += [str(wx), str(wy)]
    try:
        subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
    except Exception as e:
        notify("GusVoice", f"Controller failed: {e}")


def main() -> int:
    if not daemon_alive():
        notify("GusVoice", "Daemon not running. Start it first.")
        return 1

    # Toggle: if playing, stop.
    try:
        r = requests.get(f"{DAEMON_URL}/status", timeout=0.5)
        status = r.json()
    except Exception:
        status = {"playing": False, "paused": False}

    if status.get("playing") or status.get("paused"):
        try:
            requests.post(f"{DAEMON_URL}/stop", timeout=0.5)
        except Exception:
            pass
        notify("GusVoice", "Stopped.")
        return 0

    text = grab_selection()
    if not text:
        notify("GusVoice", "Nothing selected.")
        return 0
    if len(text) > MAX_TEXT_CHARS:
        notify("GusVoice", f"Too long: {len(text)} chars.")
        return 0

    try:
        requests.post(f"{DAEMON_URL}/speak", json={"text": text}, timeout=3)
    except Exception as e:
        notify("GusVoice", f"Daemon error: {e}")
        return 1

    launch_controller()
    return 0


if __name__ == "__main__":
    sys.exit(main())
