#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "elevenlabs>=1.50.0",
# ]
# ///
"""
GusVoice Daemon — mpv-based playback with IPC for proper pause/resume.
Exposes a localhost HTTP control surface on :7319.
"""
import hashlib
import json
import os
import signal
import socket as sock
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Optional

from elevenlabs.client import ElevenLabs
from elevenlabs import VoiceSettings


API_KEY = os.environ.get("ELEVENLABS_API_KEY") or ""
DEFAULT_VOICE_ID = "Gh7FPkdk6BeAzpZbqRVM"
DEFAULT_MODEL = "eleven_multilingual_v2"
DEFAULT_SPEED = 1.1
MAX_TEXT_CHARS = 5000

CACHE_DIR = Path.home() / ".cache" / "gus-voice"
LOG_DIR = Path.home() / ".local" / "share" / "gus-voice"
LOG_FILE = LOG_DIR / "usage.log"
MPV_BIN = "/opt/homebrew/bin/mpv"
MPV_SOCKET = "/tmp/gusvoice_mpv.sock"
PORT = 7319

CACHE_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc: Optional[subprocess.Popen] = None
        self.paused = False
        self.playing = False
        self.speed = DEFAULT_SPEED
        self.chars = 0
        self.started_at: Optional[float] = None

    def snapshot(self) -> dict:
        with self.lock:
            progress_ms = int((time.time() - self.started_at) * 1000) if self.started_at and self.playing else 0
            return {
                "playing": self.playing,
                "paused": self.paused,
                "speed": self.speed,
                "chars": self.chars,
                "progress_ms": progress_ms,
            }


state = State()
client = ElevenLabs(api_key=API_KEY) if API_KEY else None


def log(event: dict) -> None:
    event["ts"] = datetime.now(timezone.utc).isoformat()
    event["source"] = "daemon"
    try:
        with open(LOG_FILE, "a") as f:
            f.write(json.dumps(event) + "\n")
    except Exception:
        pass


def cache_key(text: str, voice: str, speed: float) -> str:
    h = hashlib.sha256()
    h.update(f"{voice}|{DEFAULT_MODEL}|{speed}|{text}".encode("utf-8"))
    return h.hexdigest()


def mpv_command(cmd: list) -> Optional[dict]:
    """Send a JSON IPC command to mpv's socket."""
    try:
        s = sock.socket(sock.AF_UNIX, sock.SOCK_STREAM)
        s.settimeout(0.5)
        s.connect(MPV_SOCKET)
        s.sendall((json.dumps({"command": cmd}) + "\n").encode())
        data = s.recv(4096)
        s.close()
        return json.loads(data.decode().splitlines()[0]) if data else None
    except Exception:
        return None


def kill_proc() -> None:
    with state.lock:
        p = state.proc
    if p and p.poll() is None:
        mpv_command(["quit"])
        try:
            p.wait(timeout=0.5)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    try:
        if os.path.exists(MPV_SOCKET):
            os.unlink(MPV_SOCKET)
    except Exception:
        pass
    with state.lock:
        state.proc = None
        state.playing = False
        state.paused = False
        state.started_at = None


def pause_proc() -> None:
    with state.lock:
        if not state.playing or state.paused:
            return
    mpv_command(["set_property", "pause", True])
    with state.lock:
        state.paused = True


def resume_proc() -> None:
    with state.lock:
        if not state.playing or not state.paused:
            return
    mpv_command(["set_property", "pause", False])
    with state.lock:
        state.paused = False


def _wait_for_socket(timeout: float = 2.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(MPV_SOCKET):
            s = sock.socket(sock.AF_UNIX, sock.SOCK_STREAM)
            try:
                s.connect(MPV_SOCKET)
                s.close()
                return True
            except Exception:
                pass
        time.sleep(0.05)
    return False


def _spawn_mpv(source: str) -> subprocess.Popen:
    """Spawn mpv to play `source` (file path or '-' for stdin)."""
    try:
        if os.path.exists(MPV_SOCKET):
            os.unlink(MPV_SOCKET)
    except Exception:
        pass
    kwargs = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    args = [
        MPV_BIN, "--no-video", "--no-terminal",
        f"--input-ipc-server={MPV_SOCKET}",
        "--force-seekable=yes",
        source,
    ]
    if source == "-":
        return subprocess.Popen(args, stdin=subprocess.PIPE, **kwargs)
    return subprocess.Popen(args, **kwargs)


def play_cached(path: Path, chars: int) -> None:
    p = _spawn_mpv(str(path))
    _wait_for_socket()
    with state.lock:
        state.proc = p
        state.playing = True
        state.paused = False
        state.chars = chars
        state.started_at = time.time()
    log({"event": "speak", "chars": chars, "cache_hit": True})
    try:
        p.wait()
    finally:
        with state.lock:
            if state.proc is p:
                state.proc = None
                state.playing = False
                state.started_at = None


def stream_and_play(text: str, speed: float) -> None:
    if not client:
        log({"event": "error", "error": "no API key"}); return

    voice = DEFAULT_VOICE_ID
    key = cache_key(text, voice, speed)
    path = CACHE_DIR / f"{key}.mp3"

    if path.exists() and path.stat().st_size > 0:
        play_cached(path, len(text))
        try:
            path.touch()
        except Exception:
            pass
        return

    p = _spawn_mpv("-")
    _wait_for_socket()
    with state.lock:
        state.proc = p
        state.playing = True
        state.paused = False
        state.chars = len(text)
        state.started_at = time.time()

    tmp = path.with_suffix(".mp3.tmp")
    log({"event": "speak", "chars": len(text), "cache_hit": False, "speed": speed})

    try:
        audio_stream = client.text_to_speech.stream(
            text=text, voice_id=voice, model_id=DEFAULT_MODEL,
            output_format="mp3_44100_128",
            voice_settings=VoiceSettings(
                stability=0.5, similarity_boost=0.75, style=0.0,
                use_speaker_boost=True, speed=speed,
            ),
        )
        with open(tmp, "wb") as f:
            for chunk in audio_stream:
                if not chunk:
                    continue
                f.write(chunk)
                try:
                    p.stdin.write(chunk)
                    p.stdin.flush()
                except BrokenPipeError:
                    break
        try:
            p.stdin.close()
        except Exception:
            pass
        tmp.replace(path)
        p.wait()
    except Exception as e:
        log({"event": "error", "error": str(e)})
        try:
            p.kill()
        except Exception:
            pass
        if tmp.exists():
            try:
                tmp.unlink()
            except Exception:
                pass
    finally:
        with state.lock:
            if state.proc is p:
                state.proc = None
                state.playing = False
                state.started_at = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args, **kwargs):
        return

    def _json(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode() or "{}")
        except Exception:
            return {}

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        if self.path == "/status":
            self._json(200, state.snapshot())
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/speak":
            body = self._body()
            text = (body.get("text") or "").strip()
            speed = float(body.get("speed") or state.speed)
            if not text:
                self._json(400, {"error": "empty text"}); return
            if len(text) > MAX_TEXT_CHARS:
                self._json(400, {"error": f"too long: {len(text)}"}); return
            kill_proc()
            with state.lock:
                state.speed = speed
            threading.Thread(target=stream_and_play, args=(text, speed), daemon=True).start()
            self._json(200, {"ok": True, "chars": len(text)})
        elif self.path == "/pause":
            pause_proc(); self._json(200, state.snapshot())
        elif self.path == "/resume":
            resume_proc(); self._json(200, state.snapshot())
        elif self.path == "/stop":
            kill_proc(); log({"event": "stop"}); self._json(200, state.snapshot())
        elif self.path == "/speed":
            body = self._body()
            try:
                v = float(body.get("speed"))
                if 0.5 <= v <= 1.5:
                    with state.lock:
                        state.speed = v
                        is_playing = state.playing
                    # Apply live to current mpv if playing
                    if is_playing:
                        mpv_command(["set_property", "speed", v])
                    self._json(200, state.snapshot())
                else:
                    self._json(400, {"error": "speed must be 0.5-1.5"})
            except Exception:
                self._json(400, {"error": "invalid speed"})
        elif self.path == "/shutdown":
            self._json(200, {"ok": True})
            threading.Thread(target=lambda: (time.sleep(0.1), os._exit(0)), daemon=True).start()
        else:
            self._json(404, {"error": "not found"})


def main() -> int:
    server = HTTPServer(("127.0.0.1", PORT), Handler)
    log({"event": "daemon_start", "port": PORT})
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        kill_proc()
        log({"event": "daemon_stop"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
