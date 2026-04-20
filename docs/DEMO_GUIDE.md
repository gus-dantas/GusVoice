# Demo Recording Guide

Two assets to produce: a **short GIF** (for the README hero) and a **45-60 second video walkthrough** (for the case study page + CV).

## Before you start

Install these once:

- **Kap** (free, macOS) for GIF recording: https://getkap.co
- **Loom** or **OBS** for video (Loom is easier, OBS is free)
- Enable macOS screen recording audio via **Loopback** (paid, ~$99) or **BlackHole** (free): https://existential.audio/blackhole — you need this to capture both mic and system audio if you're narrating over speaker output

Set your screen to 1440×900 resolution for consistent output dimensions. Clean your desktop. Turn off notifications (Focus → Do Not Disturb).

---

## Asset 1 — README GIF (10-15 seconds, no audio)

**Purpose:** visual hook at the top of the README. Silent, loops, shows the vibe fast.

**Shot list:**

1. Claude Desktop window open, focused, with a clean chat.
2. You type: *"read this aloud: Hello, I'm Gus and this is my voice on an MCP server."*
3. Hit enter. Show the tool call appear, Claude responding "Streaming N characters."
4. Pause 2 seconds (audio is playing, but GIF is silent — the tool call line is the visual payoff).
5. Loop.

**Settings:**

- Record with Kap, crop to just the Claude window.
- Export as GIF, 15fps, 720p wide max.
- Target file size: under 5MB (GitHub renders inline).
- Save as `demo.gif` in repo root. Reference in README with: `![demo](demo.gif)`.

---

## Asset 2 — Case study video walkthrough (45-60 seconds, with audio)

**Purpose:** the hero piece. Lives embedded on your case study page and linked from the CV.

**Script (rough — make it yours):**

> "This is GusVoice. An MCP server I built so Claude Desktop can speak out loud — in my own cloned voice.
>
> [show Claude chat, type a short prompt, trigger read_aloud]
>
> First word in about 400 milliseconds. Streaming from ElevenLabs straight into ffplay. No wait for the full file.
>
> [trigger the same prompt again]
>
> Second time — cache hit. Zero API call, instant playback.
>
> [cut to terminal showing cat ~/.local/share/gusvoice/usage.log]
>
> Every call is logged. Cache hit rate after a week of daily use is around 40%.
>
> [cut back to chat, trigger in Portuguese]
>
> Multilingual clone means it works in Portuguese too.
>
> Built in Python over three afternoons. Three hundred lines. The GitHub link is in the description."

**Shot list:**

1. **0:00-0:08** — Title card or hero intro. Use the case study page header as a still frame, then cut to action. Or just open straight with Claude Desktop.
2. **0:08-0:20** — First `read_aloud` demo. Type a short prompt, play the audio, let the viewer hear your cloned voice. *The voice is the hook — keep the text short so they focus on it.*
3. **0:20-0:30** — Second call, same text. Show the "Playing cached audio" response line in chat. Audio plays instantly.
4. **0:30-0:42** — Cut to terminal. Show the `usage.log` file. Scroll briefly. Highlight the `cache_hit: true` lines.
5. **0:42-0:55** — Portuguese demo. Trigger a Portuguese `read_aloud` call. Let it play.
6. **0:55-1:00** — Closing card: "github.com/gus-dantas/GusVoice" + your name.

**Settings:**

- 1080p, 30fps.
- Narrate live over the demo, not in post.
- Background music: optional, keep it quiet (-18dB under your voice).
- Export as MP4, H.264, under 50MB for easy hosting.
- Upload to Vimeo or YouTube (unlisted is fine), or host on your portfolio CDN.

---

## Embed on case-study.html

Once you have the video URL, replace the placeholder in `case-study.html`:

```html
<div class="demo-card">
  <h3>A 45-second walkthrough is worth more than this whole page.</h3>
  <p>→ DEMO.MP4 EMBED GOES HERE</p>
</div>
```

With:

```html
<div class="demo-card">
  <h3>A 45-second walkthrough is worth more than this whole page.</h3>
  <video controls poster="demo-poster.jpg" style="width:100%;max-width:800px;border-radius:4px;">
    <source src="demo.mp4" type="video/mp4">
  </video>
</div>
```

Or use a Vimeo/YouTube iframe if hosted externally.

---

## Quick tips that matter

- **Record a few takes**, pick the best. First take is almost always worse than you think.
- **Audio > video quality** for this project. Viewers forgive 720p screen recording; they don't forgive muddy audio. Use your best mic.
- **Cut the silence.** If there's a 3-second wait while audio plays, speed it up 2x in post or cut to the next beat.
- **Don't over-polish.** The authentic, slightly-raw walkthrough reads as "confident engineer shipping fast." Overly-edited reads as "marketing content." You want the first.
