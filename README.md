# GusVoice

An MCP server that lets Claude Desktop read things aloud in my own cloned voice. Built because I got tired of reading long Claude responses on screen when I'd rather be doing something else with my eyes.

Streaming playback, first word in ~400ms. Local cache so repeated phrases are free and instant. Runs as a native Model Context Protocol server, so Claude just *speaks* whenever I ask it to.

## Why

Most AI assistants give you text. Text is great until you're cooking, walking, driving, or just tired of screens. Commercial TTS products exist but they live outside the chat — you copy, paste, wait. I wanted audio inside the loop.

MCP was the right primitive. Claude Desktop exposes a tool protocol; I could plug a TTS server directly into it. Three afternoons, one cloned voice, and now Claude talks to me in my own voice.

## What it does

Three tools exposed over MCP:

- `read_aloud(text)` — streams audio out of the Mac's speakers, non-blocking
- `stop_playback()` — kills any in-flight audio
- `list_voices()` — lists available ElevenLabs voices on the configured account

Under the hood:

- ElevenLabs `text_to_speech.stream()` returns chunks as they're generated
- A background thread pipes those chunks into `ffplay` via stdin
- Every generation is saved to `~/.cache/gusvoice/` keyed by `sha256(text + voice + model + speed)`
- Cache hits skip the API call entirely and play from disk in milliseconds
- Every call is logged as JSONL to `~/.local/share/gusvoice/usage.log` for later analysis

## Architecture

```mermaid
sequenceDiagram
    participant C as Claude Desktop
    participant S as GusVoice MCP
    participant Cache as Local Cache
    participant E as ElevenLabs
    participant F as ffplay

    C->>S: read_aloud(text)
    S->>Cache: check hash
    alt cache hit
        Cache-->>S: cached mp3
        S->>F: play file
        F-->>S: audio out
    else cache miss
        S->>E: stream request
        E-->>S: audio chunks
        loop for each chunk
            S->>F: write to stdin
            S->>Cache: append to file
        end
        F-->>S: audio out
    end
    S-->>C: "Streaming N characters"
```

## Install

Requires macOS (uses `/opt/homebrew/bin/ffplay`), Python 3.10+, and an [ElevenLabs account](https://elevenlabs.io).

```bash
brew install ffmpeg
git clone https://github.com/gus-dantas/GusVoice.git
cd GusVoice
```

Then add to `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "gusvoice": {
      "command": "/path/to/uv",
      "args": ["run", "--script", "/absolute/path/to/GusVoice/server.py"],
      "env": {
        "ELEVENLABS_API_KEY": "your_key_here"
      }
    }
  }
}
```

Restart Claude Desktop. Ask it to read something aloud.

## Auto-start on login (optional)

The daemon can run as a `launchd` LaunchAgent so the ⌘⌥G hotkey and Claude Desktop find it up on every login. Put your `ELEVENLABS_API_KEY` in `~/.config/gusvoice/env` first, then:

```bash
./scripts/install-launchd.sh    # load at login, restart on crash
./scripts/uninstall-launchd.sh  # remove
```

Logs land in `/tmp/gusvoice.out.log` and `/tmp/gusvoice.err.log`.

## Config

All configurable in `server.py` (hardcoded for simplicity):

| Variable | Default | What it does |
|----------|---------|--------------|
| `DEFAULT_VOICE_ID` | My clone | Which ElevenLabs voice speaks |
| `DEFAULT_MODEL` | `eleven_multilingual_v2` | English + Portuguese + 30 others |
| `DEFAULT_SPEED` | `1.1` | Playback speed multiplier |
| `CACHE_MAX_MB` | `200` | LRU cache size cap |
| `MAX_RETRIES` | `3` | Retry count on 429/5xx with exponential backoff |

## What I learned

Env var propagation through Claude Desktop's MCP subprocess is a mess — spent two hours debugging a config that never actually loaded. Fix was to stop trusting the env block and hardcode the config I cared about. Pragmatism beat elegance.

The streaming rewrite taught me the ElevenLabs SDK's `.stream()` method needs to run on the same thread that iterates over the chunks. I had the fetch on the main thread and the iteration on a worker; it hung silently until I moved both into the worker. The MCP tool response returned in milliseconds after that.

Caching changed the economics more than I expected. After a week of daily use, cache hit rate sits around 40% — mostly Claude repeating phrases like "here's what I found" or confirmations. Real money saved on credits, and the user-facing latency on a hit is effectively zero.

## Roadmap

- Voice-in: transcribe my voice back into Claude (ElevenLabs Scribe or Whisper)
- Per-context voice profiles (calm for morning reads, energetic for code reviews)
- Usage dashboard from the JSONL log (hit rate, $ saved, latency distribution)

## License

MIT. See [LICENSE](LICENSE).

---

Built in Sydney by [Gus Dantas](https://github.com/gus-dantas). Part of a portfolio of AI automation tools I ship for retail media, marketing analytics, and commerce workflows.
