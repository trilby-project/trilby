# AGENTS.md — AI Agent Guide for Trilby

This file defines the technical context, available CLI commands, and mandatory engineering rules for any AI agent (Antigravity, Claude, Codex/ChatGPT, OpenCode, Cursor, etc.) working on or with the **Trilby** repository.

---

## 1. Repository Overview

**Trilby** is an open-source CLI (Apache 2.0) focused on audiovisual production and broadcast engineering on **Fedora and the RPM ecosystem**.

- **Zero-dependency CLI core:** the base package (`src/trilby/`) relies solely on the Python 3.10+ standard library.
- **Isolated heavy AI/audio runtimes:** tools like `faster-whisper` and `DeepFilterNet` are managed under `~/.local/share/trilby/` (`uv` virtualenvs or standalone binaries) to keep the host system Python clean.

### Codebase Layout

```text
trilby/
├── .github/workflows/ci.yml # pytest (Python 3.10–3.13) + Fedora RPM build
├── docs/
│   ├── MANIFESTO.md / .es.md
│   ├── guides/              # Step-by-step quick guides (EN/ES)
│   └── manual/              # Full Technical Reference Manual (EN/ES)
├── src/trilby/
│   ├── __init__.py          # Package version
│   ├── __main__.py          # Entry point (`python3 -m trilby`)
│   ├── cli.py               # Argument parser and ANSI/JSON output
│   ├── check.py             # Read-only system diagnostics (`trilby check`)
│   ├── encoders.py          # FFmpeg encoder probing (libx264 → libopenh264 fallback) + verified downloads
│   ├── transcribe.py        # Transcription + .ass/.srt subtitles + --burn
│   ├── audio.py             # Voice cleanup + FFmpeg tone presets (`trilby audio`)
│   ├── extract.py           # Audio track extraction (`trilby extract`)
│   ├── mic.py               # Real-time PipeWire virtual mic (`trilby mic`)
│   ├── mcp.py               # Zero-dependency MCP server over stdio (`trilby mcp`)
│   ├── clip.py              # Vertical 9:16 Shorts/Reels clip generator (`trilby clip`)
│   ├── cockpit_plugin.py    # Native Cockpit plugin installer (`trilby hub cockpit`)
│   └── hub/                 # MediaMTX broadcast ingest (`trilby hub`)
│       ├── storage.py       # Private config (0700/0600), atomic writes, URL validation, YAML rendering, secret masking
│       ├── runtime.py       # up/stop, Podman/native runtime, PID/zombie handling, LAN/Tailscale URLs
│       ├── streams.py       # Status, recording, IP cameras, RTMP relays (multistream)
│       ├── relay_supervisor.py # Auto-reconnecting RTMP relay supervisor (exponential backoff)
│       ├── markers.py       # Live cue markers with pre-roll for `trilby clip`
│       ├── usb_capture.py   # Direct V4L2 USB webcam & HDMI capture card ingest (VA-API/NVENC/CPU)
│       ├── http_ui.py       # Local web panel :8765 (token + Host/Origin checks, CSP)
│       └── ui_assets.py     # Single shared HTML + studio.js for :8765 and Cockpit :9090
├── tests/                   # pytest suite (offline, no network)
├── trilby.spec              # Fedora RPM / COPR spec
├── pyproject.toml
├── README.md / README.es.md
├── CONTRIBUTING.md / CONTRIBUTING.es.md
└── LICENSE
```

---

## 2. Available Commands (`trilby`)

Always verify flags with `trilby --help` or `trilby <subcommand> --help` before assuming options.

### `trilby check`
Read-only system diagnostics (Fedora/RPM, Wayland, PipeWire rate/quantum, per-node `/dev/dri/renderD*` VA-API, `ffmpeg` encoders cross-referenced with real GPU capabilities, V4L2 cameras, RPM/Flatpak duplicates, Podman/Docker broadcast hubs, and MCP runtime).

```bash
trilby check
trilby check --json
```

### `trilby transcribe`
Local speech transcription with word-level timestamps (`faster-whisper`, `word_timestamps=True`, `vad_filter=True`).

```bash
# Install isolated environment once (requires uv)
trilby transcribe --install-env

# Default: outputs <video>.json and animated word-highlight <video>.ass (5 words/block) alongside input
trilby transcribe "/home/user/Videos/video.mp4"

# Regenerate .ass instantly from an existing .json without re-running Whisper
trilby transcribe "/home/user/Videos/video.json" --max-words 4

# Transcribe and burn .ass subtitles into a new MP4 (<video>_subs.mp4)
trilby transcribe "/home/user/Videos/video.mp4" --burn

# Common flags: --lang es|en|pt, --model small|turbo|medium|large-v3, --srt <path>, --max-words <N>
```

### `trilby audio`
Local voice noise suppression via **DeepFilterNet** (standalone Rust binary, ~35 MB) + FFmpeg tone presets (`raw`, `natural` default, `warm`, `radio`, or `compare` to render all 4).

```bash
# Install DeepFilterNet once (~35 MB)
trilby audio --install-env

# Clean audio or compare all 4 tone presets on a 15-second clip
trilby audio "/home/user/Videos/video.mp4"
trilby audio "/home/user/Videos/video.mp4" --keep-video
trilby audio "/home/user/Videos/video.mp4" --tone compare -s 0 -t 15
```

### `trilby extract`
Extracts a 48 kHz audio track (`wav`, `mp3`, `opus`, `flac`) from any video file (`--mono`, `-s`, `-t`, `-o`).

```bash
trilby extract "/home/user/Videos/video.mp4"
trilby extract "/home/user/Videos/video.mp4" --format opus --mono
```

### `trilby mic`
Manages the real-time `Trilby Clean Mic` PipeWire virtual source using DeepFilterNet LADSPA (`~/.config/pipewire/pipewire.conf.d/99-trilby-clean-mic.conf`).

```bash
trilby mic on [--atten 85] [--tone raw|warm|radio]
trilby mic status
trilby mic off
```

### `trilby mcp`
Zero-dependency JSON-RPC 2.0 MCP server over `stdio` exposing 11 tools — `trilby_check`, `trilby_transcribe`, `trilby_audio`, `trilby_extract`, `trilby_mic_status`, `trilby_hub_status`, `trilby_hub_record`, `trilby_hub_add_camera`, `trilby_hub_remove_camera`, `trilby_hub_relay`, and `trilby_clip` — to any MCP client. Supports protocol versions `2024-11-05` and `2025-03-26`.

```bash
trilby mcp
```

### `trilby hub`
Portable broadcast ingest controller and local studio web UI over MediaMTX (`127.0.0.1:9997` REST API, `Podman` rootless or native binary, native `fMP4` segmented recording).

```bash
trilby hub up [--runtime auto|podman|native] [--segment 10m] [--retention 7d]
trilby hub status [--json]
trilby hub urls [cam1]
trilby hub record <stream> on|off
trilby hub segment 5m|10m|15m|30m|1h
trilby hub mark <stream> [label] [--pre-roll 15] [--duration 30]
trilby hub markers [--stream <name>] [--json] [--remove <id>] [--clear]
trilby hub add <name> <rtsp-url> [--record] [--retention 7d]
trilby hub add-usb <name> /dev/video0 [--size 1920x1080] [--fps 30] [--encoder auto|vaapi|nvenc|cpu] [--start]
trilby hub usb list|start|stop|remove ...
trilby hub remove <name>
trilby hub cameras [--json]
trilby hub relay add|start|stop|remove|list ...
trilby hub cockpit install|uninstall|status
trilby hub ui [--port 8765]
trilby hub stop
```

### `trilby clip`
Cuts a segment and renders a `1080x1920` (9:16) vertical MP4 (`crop` or `blur` layout) with optional DeepFilterNet audio cleanup (`--clean-audio`) and vertical safe-zone animated `.ass` subtitles (`--subs`).

```bash
trilby clip "/home/user/Videos/video.mp4" -s 120 -t 35 --layout blur --clean-audio --subs
```

---

## 3. Mandatory Rules for AI Agents

1. **Exact timestamps, never by ear:** for subtitles, cuts, or text synchronization over speech, always use `trilby transcribe` (`word_timestamps=True`) or its generated `.json`. Never estimate timings manually.
2. **Confirm before final video export/burn:** proceed freely with diagnostics, transcription, subtitle generation, and timeline setup, but **always ask for explicit user confirmation before executing final video exports or burns** (`--burn`, `--keep-video` on full videos, or `ffmpeg` renders).
3. **Zero mandatory third-party deps in core:** do not add third-party packages as mandatory dependencies in `pyproject.toml` for core commands like `trilby check`. Isolate heavy AI/ML tools under `~/.local/share/trilby/` via `uv`, standalone binaries, or Podman.
4. **Hardware diagnostic truthfulness:** when adding checks to `check.py`, cross-reference software-reported capabilities (e.g., `ffmpeg -encoders`) against verified hardware (`vainfo --display drm --device /dev/dri/renderD*`, `nvidia-smi`). Never report false positives.
5. **Clean public documentation:**
   - Always use generic example paths (`/home/user/Videos/video.mp4`), never personal local paths.
   - Maintain a sober engineering tone focused on technical excellence and verifiable results. Do not document unimplemented features.
   - Never commit temporary files, logs, or test media into the Git repository.
6. **Real end-to-end smoke test before reporting done:** mocked unit tests (`pytest`) are mandatory but never sufficient on their own for features touching `ffmpeg`, MediaMTX, PipeWire, V4L2, Podman, or the Web/Cockpit UI. Before telling the user a feature is ready, run a real live smoke check (execute the actual CLI command and inspect real logs/tracks/output) so runtime issues (permissions, binary vs. text streams, codec flags, missing JSON keys) are caught in one pass instead of back-and-forth turns.
7. **Keep modules focused:** split new subsystems into dedicated modules before a file grows past ~400–500 lines, and never duplicate UI/logic across `:8765` and Cockpit (`:9090`).
