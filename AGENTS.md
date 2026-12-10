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
├── docs/
│   ├── MANIFESTO.md         # Official public manifesto (English)
│   └── MANIFESTO.es.md      # Official public manifesto (Spanish)
├── src/trilby/
│   ├── __init__.py          # Package version
│   ├── __main__.py          # Entry point (`python3 -m trilby`)
│   ├── cli.py               # Argument parser and ANSI/JSON output
│   ├── check.py             # Read-only system diagnostics (`trilby check`)
│   ├── transcribe.py        # Transcription + .ass/.srt subtitles + --burn
│   └── audio.py             # Voice cleanup + FFmpeg tone presets (`trilby audio`)
├── pyproject.toml
├── README.md                # English README
├── README.es.md             # Spanish README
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
Local voice noise suppression via **DeepFilterNet** (standalone Rust binary, ~20 MB) + FFmpeg tone presets (`raw`, `natural` default, `warm`, `radio`, or `compare` to render all 4).

```bash
# Install DeepFilterNet once (~20 MB)
trilby audio --install-env

# Clean audio or compare all 4 tone presets on a 15-second clip
trilby audio "/home/user/Videos/video.mp4"
trilby audio "/home/user/Videos/video.mp4" --keep-video
trilby audio "/home/user/Videos/video.mp4" --tone compare -s 0 -t 15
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
