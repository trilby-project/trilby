> **English** | [Español](README.es.md)

# Trilby

[![CI](https://github.com/trilby-project/trilby/actions/workflows/ci.yml/badge.svg)](https://github.com/trilby-project/trilby/actions/workflows/ci.yml)

**Open audiovisual engineering for Fedora and the RPM ecosystem.**

Official Manifesto: [docs/MANIFESTO.md](docs/MANIFESTO.md) · **Technical Manual:** [TRILBY_MANUAL.md](docs/manual/TRILBY_MANUAL.md) · Quick Guides: [Live Studio & Multistream](docs/guides/live-studio-hub.md) · [Mic, Audio & Vertical Clips](docs/guides/vertical-clips-and-audio.md) · AI Agent Guide: [AGENTS.md](AGENTS.md)

---

## Quick Install (Fedora / Linux)

**Base requirement:** Python 3.10+ (zero external Python dependencies in core). `trilby hub` runs **MediaMTX** via rootless `podman` or a native binary; `trilby transcribe` requires `uv` and `ffmpeg`; `trilby audio`, `trilby clip`, RTMP relays, and USB capture require `ffmpeg`.

### Option 1 — Native RPM on Fedora & Rocky/Alma/RHEL 10 via COPR (recommended on RPM systems)
```bash
sudo dnf copr enable trilby-project/trilby
sudo dnf install trilby
trilby check
```

*(Optional AI/audio engines such as `faster-whisper` and `DeepFilterNet` are downloaded on demand into your home directory via `trilby transcribe --install-env` and `trilby audio --install-env`.)*

### Option 2 — One-line install with `uv` (any Linux distro)
```bash
uv tool install git+https://github.com/trilby-project/trilby.git
trilby check
```

### Option 3 — Clone the repository
```bash
git clone https://github.com/trilby-project/trilby.git
cd trilby
pip install --user --no-build-isolation --no-deps -e .
trilby check
```

*(You can also run it without installing: `PYTHONPATH=src python3 -m trilby check`.)*

---

## Available Commands (`v0.9.7`)

### 1. `trilby check`
Read-only system diagnostics for audiovisual production, recording, and streaming on Fedora/RPM:

- **System & session:** Fedora/RPM distribution, kernel version, and graphical session (`Wayland` / `X11`).
- **Audio (PipeWire):** active PipeWire status, sample rate (48 kHz), and buffer size (*quantum* / latency in ms).
- **GPU & hardware encoding:** per-DRM-node inspection (`/dev/dri/renderD*` for multi-GPU workstations), `VA-API` profiles, `NVENC`, and `ffmpeg` encoders cross-referenced against actual silicon capabilities.
- **Video capture (V4L2):** connected cameras/capture cards and supported formats (`YUYV`, `MJPEG`).
- **Tools & duplicates:** `OBS Studio`, `Kdenlive`, `Podman`, `Tailscale`, `Cockpit`, flagging duplicate RPM + Flatpak installations.
- **Broadcast & Ingest (Hub):** detects `MediaMTX`, `Datarhei Restreamer`, and `SRS` (native binaries or Podman/Docker containers).
- **Automation & MCP:** `melt` (MLT XML), `Drift`, `Natron`, `HandBrake`, `Node.js/npx`, and MCP runtime (`uv` / Python `mcp`).

```bash
trilby check
trilby check --json
```

### 2. `trilby transcribe`
Local speech transcription with word-level timestamps powered by `faster-whisper` (`word_timestamps=True`, `vad_filter=True`), running in an isolated `uv` environment.

Install the isolated environment once:

```bash
trilby transcribe --install-env
```

Transcribe an audio or video file (automatically generates `.json` and animated word-highlight `.ass` subtitles alongside the input file):

```bash
trilby transcribe "/home/user/Videos/video.mp4"
```

Transcribe and **burn the animated `.ass` subtitles directly into a new MP4** in a single command (`video_subs.mp4`):

```bash
trilby transcribe "/home/user/Videos/video.mp4" --burn
```

Regenerate `.ass` subtitles instantly from an existing `.json` without re-running Whisper:

```bash
trilby transcribe "/home/user/Videos/video.json" --max-words 4
```

Use `--srt`, `--json`, or `--ass` explicitly for static `.srt` subtitles or custom output paths, and `--lang en` / `--model turbo` to switch language or Whisper model.

### 3. `trilby audio`
Local voice noise suppression powered by **DeepFilterNet** (standalone native Rust binary, dual MIT/Apache-2.0, ~35 MB, no PyTorch) + FFmpeg broadcast tone presets (`-16 LUFS`):

- **`raw`**: DeepFilterNet only (clean, no EQ or compression).
- **`natural`** *(default)*: `highpass 70 Hz` + gentle compression + `loudnorm -16 LUFS`.
- **`warm`**: balanced warmth (`+3.5 dB` @ 120 Hz, `+1.5 dB` @ 220 Hz, `-1.5 dB` @ 4.5 kHz) + compression + `-16 LUFS`.
- **`radio`**: strong broadcast body (`+7 dB` @ 120 Hz, `+2.5 dB` @ 220 Hz, `-3 dB` @ 4.5 kHz) + compression + `-16 LUFS`.
- **`compare`**: generates all 4 tone presets on the same clip for fast A/B/C/D listening.

Install DeepFilterNet once (~35 MB):

```bash
trilby audio --install-env
```

Usage:

```bash
# Clean audio with the default 'natural' preset (outputs video_natural.mp3)
trilby audio "/home/user/Videos/video.mp4"

# Clean audio and remux back into an MP4 without re-encoding video (outputs video_natural.mp4)
trilby audio "/home/user/Videos/video.mp4" --keep-video

# Compare all 4 tone presets on the first 15 seconds
trilby audio "/home/user/Videos/video.mp4" --tone compare -s 0 -t 15
```

### 4. `trilby extract`
Extract a clean 48 kHz audio track from any video file (`wav`, `mp3`, `opus`, or `flac`):

```bash
# Default: lossless 48 kHz WAV alongside the video
trilby extract "/home/user/Videos/video.mp4"

# Extract mono Opus or MP3 from a specific segment
trilby extract "/home/user/Videos/video.mp4" --format opus --mono -s 10 -t 30
```

### 5. `trilby mic`
Real-time virtual clean microphone on **PipeWire** (**`Trilby Clean Mic`**) powered by the **DeepFilterNet LADSPA** plugin (`libdeep_filter_ladspa.so`, dual MIT/Apache-2.0). Removes keyboard clicks, fan noise, and background hum live across OBS Studio, Discord, Zoom, and browsers.

```bash
# Enable real-time virtual clean mic (downloads LADSPA plugin automatically if missing)
trilby mic on

# Enable with native PipeWire EQ warmth ('warm' or 'radio' inspired by Shure SM7B)
trilby mic on --tone radio

# Check live PipeWire status
trilby mic status

# Disable and remove the PipeWire filter cleanly
trilby mic off
```

### 6. `trilby mcp`
Zero-dependency **Model Context Protocol (MCP)** server over `stdio` (JSON-RPC 2.0) exposing all 13 Trilby tools (`trilby_check`, `trilby_transcribe`, `trilby_audio`, `trilby_extract`, `trilby_mic_status`, `trilby_hub_status`, `trilby_hub_record`, `trilby_hub_add_camera`, `trilby_hub_remove_camera`, `trilby_hub_relay`, `trilby_hub_markers`, `trilby_hub_usb`, `trilby_clip`) natively to any MCP-compatible AI client (Antigravity, Claude Desktop/Code, Codex, OpenCode, Cursor).

Add to your MCP client configuration (e.g. `~/.gemini/config/mcp_config.json` or `claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "trilby": {
      "command": "trilby",
      "args": ["mcp"]
    }
  }
}
```

### 7. `trilby hub`
Portable broadcast ingest, IP camera manager, live Multiview mosaic, and native **Cockpit** tab built on **MediaMTX** (MIT). Launches MediaMTX via rootless **Podman** (Linux) or native binary, controls native crash-resilient **`fMP4`** recording with configurable disk retention over MediaMTX's local REST API (`127.0.0.1:9997`), and serves a zero-dependency studio & multiview web UI (`http://127.0.0.1:8765`).

```bash
# Generate mediamtx.yml and start MediaMTX (rootless Podman or native binary)
trilby hub up

# Add an IP camera (RTSP/SRT/RTMP) with 7-day disk retention (hot-loads live)
trilby hub add cam_patio "rtsp://user:pass@192.168.0.50:554/stream1" --retention 7d --record

# List or remove configured IP cameras
trilby hub cameras
trilby hub remove cam_patio

# Print ready-to-copy SRT, RTSP, RTMP, and WebRTC URLs (LAN + Tailscale)
trilby hub urls cam1

# Check active streams and recording status
trilby hub status

# Toggle native fMP4 recording on a live stream & adjust block size (5m, 10m, 15m, 30m, 1h, 24h)
trilby hub record cam1 on
trilby hub segment 30m

# Drop live cue markers (with cross-block pre-roll stitching) and render/transcribe clips
trilby hub mark cam1 "Key moment" --pre-roll 15 --duration 30
trilby hub markers
trilby hub clip <marker_id> --layout crop --subs --clean-audio
trilby hub transcribe <marker_id>

# Direct USB webcam / HDMI-to-USB capture ingest (V4L2 + VA-API/NVENC/CPU + PipeWire audio)
trilby hub add-usb cam_usb /dev/video0 --size 1920x1080 --fps 30 --audio default --start
trilby hub usb list

# Multistream to YouTube, Twitch, Cloudflare Stream, or Kick (auto-reconnecting supervisor)
trilby hub relay add youtube cam1 "rtmp://a.rtmp.youtube.com/live2/YOUR_KEY"
trilby hub relay start youtube
trilby hub relay list
trilby hub relay stop youtube

# Start the local studio & live Multiview web UI (http://127.0.0.1:8765)
trilby hub ui

# Native Fedora / RHEL Cockpit sidebar tab (https://localhost:9090/trilby-hub)
# Installed automatically by the RPM/COPR package; run manually for source/dev installs:
trilby hub cockpit install
trilby hub cockpit status

# Stop MediaMTX cleanly
trilby hub stop
```

### 8. `trilby clip`
Cut a segment and export a **1080x1920 (`9:16`)** vertical MP4 ready for YouTube Shorts, Instagram Reels, and TikTok in a single video encode pass:

- **`--layout crop`** *(default)*: center-crops `16:9` to fill `1080x1920` with Lanczos scaling + Contrast Adaptive Sharpening (`--sharpen 0.35` by default).
- **`--layout blur`**: keeps the full `16:9` frame centered over a blurred background (ideal for slides, screen recordings, or charts).
- **`--subs`**: transcribes the clip and burns vertical safe-zone animated `.ass` subtitles (3 words/block).
- **`--clean-audio`**: cleans voice noise via DeepFilterNet before rendering (configurable with `--audio-tone` and `--atten <dB>`).

```bash
# Center-cropped 35s vertical clip starting at 120s
trilby clip "/home/user/Videos/video.mp4" -s 120 -t 35

# Blurred full-frame vertical clip with cleaned audio and animated vertical subtitles
trilby clip "/home/user/Videos/video.mp4" -s 120 -t 35 --layout blur --clean-audio --subs
```

---

## Support the Project

If Trilby saves you time in your audiovisual or broadcast workflow and you'd like to support ongoing development:

- **Cafecito (Argentina / Mercado Pago):** https://cafecito.app/trilby
- **USDT (BNB Smart Chain BEP20 / Polygon):** `0x8D833b77c0D27bCcA8786138b8574fB9769D0Fc1`
- **USDT (Tron TRC20):** `TBU8h5vTA7MB2QrX79Q3ccXMjQuMdR3K7o`

---

## License

Apache License 2.0 — see [LICENSE](LICENSE).
