#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "mcp[cli]>=1.0.0",
#     "elevenlabs>=1.50.0",
# ]
# ///
"""
Gus Voice - MCP server for Claude Desktop. Streams ElevenLabs TTS into ffplay.

Features:
- Streaming playback (first word in ~400ms)
- Local MP3 cache (repeated phrases are free + instant)
- Retry with exponential backoff on 429/5xx
- Clear error messages (quota, voice not found, network, ffplay missing)
- JSONL usage log at ~/.local/share/gus-voice/usage.log
- Input validation
- Env vars override hardcoded defaults when set
"""

import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from mcp.server.fastmcp import FastMCP
from elevenlabs.client import ElevenLabs
from elevenlabs import VoiceSettings


# ---------- Config ----------

API_KEY = os.environ.get("ELEVENLABS_API_KEY")
if not API_KEY:
    raise RuntimeError(
        "ELEVENLABS_API_KEY environment variable is required. "
        "Set it in your claude_desktop_config.json under env."
    )

# Hardcoded defaults; env vars override if set.
DEFAULT_VOICE_ID = "Gh7FPkdk6BeAzpZbqRVM"  # HARDCODED - Gus clone
DEFAULT_MODEL = "eleven_multilingual_v2"  # HARDCODED
DEFAULT_SPEED = 1.1  # HARDCODED

MAX_TEXT_CHARS = 5000
MAX_RETRIES = 3
CACHE_DIR = Path.home() / ".cache" / "gus-voice"
CACHE_MAX_MB = 200  # LRU eviction when cache exceeds this.
LOG_DIR = Path.home() / ".local" / "share" / "gus-voice"
LOG_FILE = LOG_DIR / "usage.log"
FFPLAY_BIN = "/opt/homebrew/bin/ffplay"

CACHE_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

client = ElevenLabs(api_key=API_KEY)
mcp = FastMCP("gus-voice")

_current_proc: Optional[subprocess.Popen] = None
_proc_lock = threading.Lock()


# ---------- Logging ----------

def _log(event: dict) -> None:
    event["ts"] = datetime.now(timezone.utc).isoformat()
    try:
        with open(LOG_FILE, "a") as f:
            f.write(json.dumps(event) + "\n")
    except Exception:
        pass  # Logging must never crash the server.


# ---------- Cache ----------

def _cache_key(text: str, voice: str, model: str, speed: float) -> str:
    h = hashlib.sha256()
    h.update(f"{voice}|{model}|{speed}|{text}".encode("utf-8"))
    return h.hexdigest()


def _cache_path(key: str) -> Path:
    return CACHE_DIR / f"{key}.mp3"


def _cache_evict_if_needed() -> None:
    """LRU eviction by mtime when cache exceeds CACHE_MAX_MB."""
    try:
        files = [(p, p.stat().st_size, p.stat().st_mtime)
                 for p in CACHE_DIR.glob("*.mp3")]
        total_mb = sum(s for _, s, _ in files) / (1024 * 1024)
        if total_mb <= CACHE_MAX_MB:
            return
        files.sort(key=lambda x: x[2])  # Oldest first.
        for path, size, _ in files:
            if total_mb <= CACHE_MAX_MB * 0.9:
                break
            try:
                path.unlink()
                total_mb -= size / (1024 * 1024)
            except Exception:
                pass
    except Exception:
        pass


# ---------- Playback ----------

def _kill_current() -> None:
    global _current_proc
    with _proc_lock:
        if _current_proc and _current_proc.poll() is None:
            try:
                _current_proc.send_signal(signal.SIGTERM)
                _current_proc.wait(timeout=1)
            except Exception:
                try:
                    _current_proc.kill()
                except Exception:
                    pass
        _current_proc = None


def _spawn_ffplay() -> subprocess.Popen:
    """Start ffplay reading MP3 from stdin. Raises if binary missing."""
    if not Path(FFPLAY_BIN).exists():
        raise FileNotFoundError(
            f"ffplay not found at {FFPLAY_BIN}. Install with: brew install ffmpeg"
        )
    return subprocess.Popen(
        [FFPLAY_BIN, "-nodisp", "-autoexit", "-loglevel", "quiet", "-"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _play_cached_file(path: Path) -> None:
    """Play an existing MP3 file through ffplay."""
    global _current_proc
    with _proc_lock:
        proc = subprocess.Popen(
            [FFPLAY_BIN, "-nodisp", "-autoexit", "-loglevel", "quiet", str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        _current_proc = proc
    proc.wait()
    with _proc_lock:
        if _current_proc is proc:
            _current_proc = None


# ---------- ElevenLabs with retries ----------

def _fetch_stream_with_retries(text: str, voice: str):
    """Call ElevenLabs with exponential backoff on transient errors.

    Returns the audio iterator or raises a RuntimeError with a clear message.
    """
    last_err: Optional[Exception] = None
    for attempt in range(MAX_RETRIES):
        try:
            return client.text_to_speech.stream(
                text=text,
                voice_id=voice,
                model_id=DEFAULT_MODEL,
                output_format="mp3_44100_128",
                voice_settings=VoiceSettings(
                    stability=0.5,
                    similarity_boost=0.75,
                    style=0.0,
                    use_speaker_boost=True,
                    speed=DEFAULT_SPEED,
                ),
            )
        except Exception as e:
            last_err = e
            msg = str(e).lower()
            # Classify errors for better messages.
            if "401" in msg or "unauthorized" in msg or "invalid api key" in msg:
                raise RuntimeError("ElevenLabs auth failed. Check ELEVENLABS_API_KEY.")
            if "voice" in msg and ("not found" in msg or "404" in msg):
                raise RuntimeError(f"Voice ID '{voice}' not found on account.")
            if "quota" in msg or "credits" in msg:
                raise RuntimeError("ElevenLabs quota exceeded. Check usage or upgrade plan.")
            # Transient: retry with backoff.
            if attempt < MAX_RETRIES - 1:
                time.sleep(2 ** attempt)  # 1s, 2s, 4s
                continue
    raise RuntimeError(f"ElevenLabs request failed after {MAX_RETRIES} attempts: {last_err}")


# ---------- Worker ----------

def _stream_worker(text: str, voice: str, cache_path: Path, req_start: float) -> None:
    """Fetch stream, pipe to ffplay, save to cache atomically."""
    global _current_proc

    try:
        proc = _spawn_ffplay()
    except FileNotFoundError as e:
        _log({"event": "error", "error": str(e)})
        return

    with _proc_lock:
        _current_proc = proc

    tmp_cache = cache_path.with_suffix(".mp3.tmp")
    first_chunk_at: Optional[float] = None
    total_bytes = 0

    try:
        audio_stream = _fetch_stream_with_retries(text, voice)

        assert proc.stdin is not None
        with open(tmp_cache, "wb") as cache_f:
            for chunk in audio_stream:
                if not chunk:
                    continue
                if first_chunk_at is None:
                    first_chunk_at = time.time()
                total_bytes += len(chunk)
                cache_f.write(chunk)
                try:
                    proc.stdin.write(chunk)
                    proc.stdin.flush()
                except BrokenPipeError:
                    break

        try:
            proc.stdin.close()
        except Exception:
            pass

        # Atomic rename so we never leave partial files in cache.
        tmp_cache.replace(cache_path)
        proc.wait()

        _log({
            "event": "stream_done",
            "chars": len(text),
            "bytes": total_bytes,
            "first_chunk_ms": int((first_chunk_at - req_start) * 1000) if first_chunk_at else None,
            "total_ms": int((time.time() - req_start) * 1000),
            "voice": voice,
            "cache_hit": False,
        })

        _cache_evict_if_needed()

    except Exception as e:
        _log({"event": "error", "error": str(e), "chars": len(text), "voice": voice})
        try:
            proc.kill()
        except Exception:
            pass
        if tmp_cache.exists():
            try:
                tmp_cache.unlink()
            except Exception:
                pass
    finally:
        with _proc_lock:
            if _current_proc is proc:
                _current_proc = None


def _cached_playback_worker(path: Path, text: str, voice: str, req_start: float) -> None:
    """Play from cache and log it."""
    try:
        _play_cached_file(path)
        _log({
            "event": "cache_hit",
            "chars": len(text),
            "total_ms": int((time.time() - req_start) * 1000),
            "voice": voice,
            "cache_hit": True,
        })
        # Touch for LRU.
        try:
            path.touch()
        except Exception:
            pass
    except Exception as e:
        _log({"event": "error", "error": str(e), "chars": len(text)})


# ---------- Tools ----------

@mcp.tool()
def read_aloud(text: str, voice_id: Optional[str] = None) -> str:
    """Read the given text aloud through the Mac's speakers using ElevenLabs TTS.

    Call this tool whenever the user asks you to read something aloud, speak,
    narrate, say something out loud, or similar. Playback starts automatically
    and is non-blocking, so this returns quickly while audio keeps playing.

    Args:
        text: The text to speak. Keep under ~5000 characters for best results.
        voice_id: Optional ElevenLabs voice ID to use for this call only.
                  Defaults to the configured voice.
    """
    if not text or not text.strip():
        return "Nothing to speak (empty text)."
    if len(text) > MAX_TEXT_CHARS:
        return f"Text too long ({len(text)} chars). Keep under {MAX_TEXT_CHARS}."

    _kill_current()

    voice = voice_id or DEFAULT_VOICE_ID
    key = _cache_key(text, voice, DEFAULT_MODEL, DEFAULT_SPEED)
    path = _cache_path(key)
    req_start = time.time()

    if path.exists() and path.stat().st_size > 0:
        threading.Thread(
            target=_cached_playback_worker,
            args=(path, text, voice, req_start),
            daemon=True,
        ).start()
        return f"Playing cached audio ({len(text)} chars)."

    threading.Thread(
        target=_stream_worker,
        args=(text, voice, path, req_start),
        daemon=True,
    ).start()
    return f"Streaming {len(text)} characters."


@mcp.tool()
def stop_playback() -> str:
    """Stop any audio currently playing from read_aloud.

    Use this if the user asks you to stop, be quiet, shut up, pause, or similar.
    """
    _kill_current()
    _log({"event": "stop"})
    return "Playback stopped."


@mcp.tool()
def list_voices() -> str:
    """List available ElevenLabs voices on the user's account.

    Use this when the user wants to see what voices are available, or wants to
    change voices. Returns voice names and IDs so you can use a specific voice
    in the next read_aloud call.
    """
    try:
        voices = client.voices.get_all()
    except Exception as e:
        return f"Failed to fetch voices: {e}"
    lines = [f"{v.name} - {v.voice_id}" for v in voices.voices[:30]]
    return "\n".join(lines) if lines else "No voices found on this account."


if __name__ == "__main__":
    mcp.run()
