> **English** | [Español](TRILBY_MANUAL.es.md)

# Trilby Technical Reference Manual (`v0.9.6`)

**Open audiovisual engineering, broadcast ingest, and AI/MCP automation for Fedora and the RPM ecosystem.**

*(Looking for quick walkthroughs? Keep using the step-by-step guides: [Live Studio & Multistream](../guides/live-studio-hub.md) and [Mic, Audio & Vertical Clips](../guides/vertical-clips-and-audio.md).)*

---

## Table of Contents

1. [System Architecture](#1-system-architecture)
2. [Installation & Directory Layout](#2-installation--directory-layout)
3. [Command Reference & Internals](#3-command-reference--internals)
   - [3.1 `trilby check`](#31-trilby-check)
   - [3.2 `trilby transcribe`](#32-trilby-transcribe)
   - [3.3 `trilby audio`](#33-trilby-audio)
   - [3.4 `trilby extract`](#34-trilby-extract)
   - [3.5 `trilby mic`](#35-trilby-mic)
   - [3.6 `trilby hub`](#36-trilby-hub)
   - [3.7 `trilby clip`](#37-trilby-clip)
   - [3.8 `trilby mcp`](#38-trilby-mcp)
4. [Network, Ports & Remote Production](#4-network-ports--remote-production)
5. [Troubleshooting Reference](#5-troubleshooting-reference)

---

## 1. System Architecture

Trilby is structured in three decoupled layers built on permissive open-source foundations (Apache 2.0 / MIT / BSD), with **zero external Python runtime dependencies** in the core CLI:

```text
┌────────────────────────────────────────────────────────────────────────────┐
│  LAYER 1 · Trilby Hub (Ingest, Routing, Recording, Markers & Multistream)  │
│  OBS / Mobile (SRT/RTMP/WHIP) + IP Cameras (RTSP) + USB/HDMI (V4L2)        │
│        └──► MediaMTX (rootless Podman or native binary)                    │
│               ├──► Crash-resilient fMP4 blocks + Live Cue Markers          │
│               ├──► Low-latency previews (WebRTC ~0.2s / LL-HLS ~2s)        │
│               ├──► Auto-reconnecting RTMP Relays (ffmpeg -c:v copy + AAC)  │
│               └──► Control: Local API :9997 ◄── Web UI :8765 / Cockpit     │
├────────────────────────────────────────────────────────────────────────────┤
│  LAYER 2 · Trilby Studio (Local Fedora / RPM Workstation)                  │
│  trilby check (DRM/VA-API, PipeWire, V4L2, RPM/Flatpak)                    │
│  trilby mic   (PipeWire filter-chain + DeepFilterNet LADSPA + biquad EQ)   │
│  trilby audio / trilby extract (DeepFilterNet Rust + FFmpeg -16 LUFS)      │
├────────────────────────────────────────────────────────────────────────────┤
│  LAYER 3 · Trilby Factory (AI Post-Production & Agent Automation)          │
│  trilby transcribe (faster-whisper isolated uv env -> .json / .ass / .srt) │
│  trilby clip       (Single-pass 1080x1920 crop/blur + CAS + vertical .ass) │
│  trilby mcp        (Zero-dependency JSON-RPC 2.0 MCP server, 11 tools)     │
└────────────────────────────────────────────────────────────────────────────┘
```

### Key Engineering Principles
- **Zero system pollution:** The core CLI uses Python 3.10+ standard library only. Heavy AI/audio runtimes (`faster-whisper`, `DeepFilterNet`) are installed on demand into isolated XDG user directories under `~/.local/share/trilby/`.
- **Single-pass video processing:** `trilby clip` extracts/cleans audio and generates subtitles *before* encoding video once (`libx264 -crf 18`), preventing generational quality loss.
- **UI decoupled from OS management:** `trilby hub ui` (`:8765`) runs independently of Cockpit on any UNIX-like host; the Fedora/RHEL Cockpit tab (`trilby hub cockpit install`) is an optional native layer on top of the exact same CLI.

---

## 2. Installation & Directory Layout

### Installation Methods
1. **Fedora / Rocky 10 / AlmaLinux 10 / RHEL 10 (COPR RPM):**
   ```bash
   sudo dnf copr enable trilby-project/trilby
   sudo dnf install trilby
   ```
2. **Any Linux distribution (`uv`):**
   ```bash
   uv tool install git+https://github.com/trilby-project/trilby.git
   ```
3. **Editable source install:**
   ```bash
   git clone https://github.com/trilby-project/trilby.git
   cd trilby
   pip install --user --no-build-isolation --no-deps -e .
   ```

### Filesystem & XDG Paths

| Purpose | Path |
| :--- | :--- |
| Hub config (`mediamtx.yml`, `state.json`, `cameras.json`, `relays.json`) | `~/.config/trilby/hub/` |
| RTMP relay logs (`<destination>.log`) | `~/.config/trilby/hub/relays/` |
| PipeWire virtual microphone filter | `~/.config/pipewire/pipewire.conf.d/99-trilby-clean-mic.conf` |
| Isolated `faster-whisper` Python 3.12 runtime | `~/.local/share/trilby/envs/transcribe/` |
| Standalone `deep-filter` Rust binary (~35 MB) | `~/.local/share/trilby/bin/deep-filter` |
| DeepFilterNet LADSPA plugin for PipeWire | `~/.local/share/trilby/ladspa/libdeep_filter_ladspa.so` |
| Native Cockpit plugin (user / system) | `~/.local/share/cockpit/trilby-hub/` or `/usr/share/cockpit/trilby-hub/` |
| Default `fMP4` recordings folder | `~/Videos/TrilbyHub/` (or `~/Vídeos/TrilbyHub/`) |

---

## 3. Command Reference & Internals

### 3.1 `trilby check`
Read-only host audit for audiovisual production and broadcast.

```bash
trilby check          # Human-readable colored report
trilby check --json   # Structured JSON output (version + checks[])
```

**What it inspects:**
- **OS & Session:** Distribution, kernel version, graphical session (`Wayland` vs `X11`).
- **PipeWire Audio:** Active daemon check, sample rate (target `48000 Hz`), buffer *quantum* and derived latency in milliseconds (`quantum / rate * 1000`).
- **Per-DRM-Node GPU Encoding:** Iterates every `/dev/dri/renderD*` node via `vainfo` to distinguish full hardware encoders (e.g. Intel iHD QuickSync/VA-API) from decode-only silicon (e.g. AMD Navi 24 / RX 6400), then cross-references `ffmpeg -encoders` against verified hardware profiles.
- **V4L2 Capture Devices:** Detects connected USB webcams and HDMI-to-USB capture cards and their pixel formats (`YUYV`, `MJPEG`).
- **Tools & Duplicates:** Checks OBS Studio, Kdenlive, Podman, Tailscale, Cockpit, MediaMTX/Restreamer/SRS, `melt`, Drift, Natron, HandBrake, Node.js, and `uv`. Flags duplicate RPM + Flatpak installs (e.g. OBS) that can cause split profiles or PipeWire/VA-API mismatches.
- **Exit code:** `0` if no check has status `FAIL`; `1` if one or more checks report `FAIL`.

---

### 3.2 `trilby transcribe`
Local speech-to-text with exact word-level timestamps using **`faster-whisper`** (CTranslate2 `int8`, `vad_filter=True`, `word_timestamps=True`).

```bash
trilby transcribe --install-env
trilby transcribe "/home/user/Videos/video.mp4" [options]
```

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--lang` | `es` | Spoken language ISO code (`es`, `en`, `pt`, etc.). |
| `--model` | `small` | Whisper model: `tiny`, `base`, `small`, `medium`, `turbo`, `large-v3`. |
| `--device` | `cpu` | Inference device: `cpu`, `cuda`, `auto`. |
| `--compute-type` | `int8` | Precision: `int8`, `float16`, `float32`. |
| `--max-words` | `5` | Maximum words per animated `.ass` block. |
| `--json <path>` | `<input>.json` | Word-level timestamp JSON output path. |
| `--ass <path>` | `<input>.ass` | Animated word-highlight `.ass` output path (`#FFE533` active highlight, BGR `&H0033E5FF&`). |
| `--srt <path>` | *(off)* | Optional static `.srt` subtitle output path. |
| `--burn [out.mp4]` | *(off)* | Burn generated `.ass` into MP4 in one step (default `<video>_subs.mp4`). |
| `--install-env` | — | Create isolated Python 3.12 `uv` environment with `faster-whisper` and `av<17`. |

**Fast regeneration trick:** Passing an existing `.json` file (`trilby transcribe video.json --max-words 3`) regenerates `.ass` / `.srt` instantaneously without re-running Whisper.

---

### 3.3 `trilby audio`
Local voice noise suppression powered by **DeepFilterNet v0.5.6** (native Rust musl binary, ~35 MB, MIT/Apache-2.0, zero PyTorch) combined with FFmpeg broadcast tone chains normalized to **`-16 LUFS`** (`TP=-1.5 dB`, `LRA=9`).

```bash
trilby audio --install-env
trilby audio "/home/user/Videos/video.mp4" [options]
```

| Preset (`--tone`) | Internal FFmpeg Audio Chain (after DeepFilterNet) |
| :--- | :--- |
| `raw` | None (DeepFilterNet output only). |
| `natural` *(default)* | `highpass=f=70`, gentle `acompressor` (`-20 dB`, `2.5:1`), `alimiter=-1.5 dB`, `loudnorm -16 LUFS`. |
| `warm` | `highpass=f=70`, EQ `+3.5 dB @ 120 Hz`, `+1.5 dB @ 220 Hz`, `-1.5 dB @ 4.5 kHz`, `acompressor` (`3.2:1`), `alimiter`, `loudnorm`. |
| `radio` | `highpass=f=70`, EQ `+7.0 dB @ 120 Hz`, `+2.5 dB @ 220 Hz`, `-3.0 dB @ 4.5 kHz`, `acompressor` (`4:1`), `alimiter`, `loudnorm`. |
| `compare` | Renders all 4 presets (`_raw`, `_natural`, `_warm`, `_radio`) on the same segment for A/B/C/D evaluation. |

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--atten <dB>` | `85` | DeepFilterNet maximum noise attenuation in dB. Use `85` for close microphones; lower to `10–20` for distant voices in reverberant/noisy rooms. |
| `--keep-video` | *(off)* | Remux cleaned audio back into MP4 without re-encoding video (`-c:v copy`). |
| `-s, --start` / `-t, --duration` | — | Process a specific time range (in seconds or `HH:MM:SS`). |
| `-o, --output` | *(auto)* | Custom output path. |

---

### 3.4 `trilby extract`
Fast 48 kHz broadcast-standard audio extraction from any video container.

```bash
trilby extract "/home/user/Videos/video.mp4" [--format wav|mp3|opus|flac] [--mono] [-s START] [-t DUR] [-o OUT]
```

---

### 3.5 `trilby mic`
Creates a persistent real-time virtual microphone (**`Trilby Clean Mic`**) inside **PipeWire** using `libpipewire-module-filter-chain` + `libdeep_filter_ladspa.so` and optional native PipeWire biquad EQ stages:

```bash
trilby mic on [--tone raw|warm|radio] [--atten 85]
trilby mic status
trilby mic off
trilby mic install
```

| Tone Preset | Native PipeWire Biquad Filter Stages |
| :--- | :--- |
| `raw` *(default)* | DeepFilterNet LADSPA only. |
| `warm` | `bq_highpass` 75 Hz → `bq_peaking` +3.0 dB @ 135 Hz → `bq_highshelf` -1.2 dB @ 6 kHz. |
| `radio` | SM7B-inspired broadcast curve: `bq_highpass` 80 Hz → `+4.5 dB @ 130 Hz` → `-2.0 dB @ 380 Hz` (de-mud) → `+1.8 dB @ 3 kHz` (presence) → `-2.5 dB @ 6 kHz` (silky roll-off). |

**Operational notes:**
- `trilby mic on` writes `~/.config/pipewire/pipewire.conf.d/99-trilby-clean-mic.conf` and restarts `pipewire`, `pipewire-pulse`, and `wireplumber`.
- In **OBS Studio**, select **`Trilby Clean Mic`** via **Audio Input Capture (PulseAudio)** (which routes natively through `pipewire-pulse` in mono with minimal CPU overhead).
- Flatpak apps (browsers, Flatpak OBS) opened *before* `trilby mic on` must be restarted once to re-enumerate PipeWire nodes.

---

### 3.6 `trilby hub`
Portable broadcast ingest, `fMP4` recorder, IP camera manager, live Multiview mosaic, RTMP multistreamer, and native Cockpit plugin built on **MediaMTX** (MIT).

#### Core Lifecycle
```bash
trilby hub up [--runtime auto|podman|native] [--recordings-dir PATH] [--segment 10m] [--retention 0s]
trilby hub status [--json]
trilby hub urls [stream]
trilby hub record <stream> <on|off>
trilby hub segment <5m|10m|15m|30m|1h>
trilby hub ui [--host 127.0.0.1] [--port 8765]
trilby hub stop
```

- **Crash-resilient `fMP4`:** MediaMTX writes `fMP4` fragments every `1s` (`recordPartDuration: 1s`) grouped into segments (`recordSegmentDuration`, default `10m`, changeable live via `trilby hub segment` or UI dropdown). A power outage loses at most ~1 second instead of corrupting the entire file.
- **Decoupled lifecycle:** Stopping `trilby hub ui` (`Ctrl+C`) does **not** stop MediaMTX or active recordings. Running `trilby hub stop` cleanly stops MediaMTX **and** terminates all active RTMP relay processes.
- **Web panel security (`:8765`):** every control action requires a per-session random token embedded in the page (`X-Trilby-Token`), a `Content-Type: application/json` body, and an allowed `Host`/`Origin`; responses carry a strict Content-Security-Policy. Configuration files under `~/.config/trilby/hub/` are owner-only (`0700`/`0600`). With `--host 0.0.0.0` the panel is only served at the one-time URL `http://<lan-ip>:8765/?key=...` printed in the console (new key on every start); anyone holding that URL can control the Hub, so prefer Cockpit (`:9090`, authenticated), Tailscale, or an SSH tunnel for remote access.

#### IP Cameras (RTSP / SRT / RTMP / HTTP Pull)
```bash
trilby hub add <name> "<source_url>" [--retention 7d] [--record] [--always-on]
trilby hub cameras [--json]
trilby hub remove <name>
```
- Persists to `~/.config/trilby/hub/cameras.json` and hot-loads immediately into MediaMTX via `POST /v3/config/paths/add/<name>` (no restart needed).
- Human durations like `7d` are automatically converted to Go/MediaMTX format (`168h`).
- Enabling `--record` automatically forces `sourceOnDemand: no` so continuous 24/7 recording works even with zero active viewers.
- Embedded URL passwords (`rtsp://user:pass@...`) are masked (`rtsp://user:***@...`) in CLI, JSON, and web UI outputs.

#### RTMP Multistreaming (`trilby hub relay`)
```bash
trilby hub relay add <name> <stream> "<rtmp_url_with_key>" [--audio-copy]
trilby hub relay start <name>
trilby hub relay stop <name>
trilby hub relay list [--json]
trilby hub relay remove <name>
```
- Runs a detached host `ffmpeg` process per destination pulling from `rtsp://127.0.0.1:8554/<stream>` over loopback TCP:
  - **Video:** `-c:v copy` (~0% CPU/GPU overhead, zero quality loss).
  - **Audio:** `-c:a aac -b:a 160k -ar 48000` by default (~0.5% CPU) so YouTube, Twitch, Cloudflare Stream, Bunny Stream, and Kick work reliably even when OBS sends **Opus** for instant WebRTC preview. Use `--audio-copy` if your source is already AAC.
- **Bandwidth math:** Upload bandwidth scales linearly per active destination (e.g. a 6 Mbps stream relayed to 3 platforms uses `6 × 3 = 18 Mbps` upload).
- Stream keys are masked in display outputs (`rtmp://.../live2/***xxxx`). Per-relay logs live in `~/.config/trilby/hub/relays/<name>.log`.

#### Native Fedora / RHEL Cockpit Plugin
```bash
trilby hub cockpit install [--system]
trilby hub cockpit status
trilby hub cockpit uninstall [--system]
```
- Installs `manifest.json` + `index.html` into `~/.local/share/cockpit/trilby-hub/` (or `/usr/share/cockpit/trilby-hub/` with `--system`).
- Communicates with `trilby` directly over Cockpit's authenticated session (`cockpit.spawn`), so **Cockpit (`https://localhost:9090/trilby-hub`) works without running `trilby hub ui` (`:8765`)**.

---

### 3.7 `trilby clip`
Single-pass `1080×1920` (`9:16`) vertical clip generator for YouTube Shorts, Instagram Reels, and TikTok.

```bash
trilby clip "/home/user/Videos/video.mp4" -s 120 -t 35 [options]
```

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--layout` | `crop` | `crop` (center fill `1080×1920`) or `blur` (full `16:9` centered over blurred/darkened background). |
| `--sharpen <0.0–1.0>` | `0.35` (`crop`), `0.0` (`blur`) | Lanczos scaling + AMD FidelityFX Contrast Adaptive Sharpening (`cas`). Set `0` to disable. |
| `--clean-audio` | *(off)* | Run DeepFilterNet + tone chain before rendering. |
| `--audio-tone` | `natural` | `raw`, `natural`, `warm`, `radio`. |
| `--atten <dB>` | `85` | DeepFilterNet attenuation limit when `--clean-audio` is enabled. |
| `--subs` | *(off)* | Transcribe segment and burn vertical safe-zone `.ass` (`PlayRes 1080×1920`, `font_size=76`, `margin_v=340`). |
| `--lang` / `--model` / `--max-words` | `es` / `small` / `3` | Subtitle language, Whisper model, and words per block. |

---

### 3.8 `trilby mcp`
Zero-dependency **Model Context Protocol (MCP)** server speaking JSON-RPC 2.0 (`protocolVersion: 2024-11-05`) over `stdin`/`stdout`.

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

**Exposed Tools (11):**
`trilby_check`, `trilby_transcribe`, `trilby_audio`, `trilby_extract`, `trilby_mic_status`, `trilby_hub_status`, `trilby_hub_record`, `trilby_hub_add_camera`, `trilby_hub_remove_camera`, `trilby_hub_relay`, `trilby_clip`.

---

## 4. Network, Ports & Remote Production

| Port | Protocol | Bind Scope | Purpose |
| :--- | :--- | :--- | :--- |
| `9997` | HTTP (REST API) | `127.0.0.1` only | Internal MediaMTX control API (never exposed to LAN/WAN). |
| `8765` | HTTP (Web UI) | `127.0.0.1` (default) | Standalone Trilby Hub Studio & Multiview UI. |
| `9090` | HTTPS (Cockpit) | Host | Optional Fedora/RHEL Cockpit web console (`/trilby-hub`). |
| `8890` | UDP (SRT) | All interfaces | Low-latency ingest from OBS, mobile apps, or remote Tailscale nodes. |
| `8554` | TCP/UDP (RTSP) | All interfaces | Local OBS read (`rtsp://127.0.0.1:8554/<stream>`) & IP camera routing. |
| `1935` | TCP (RTMP) | All interfaces | Legacy RTMP ingest (e.g. OBS `pgm` feed back into Hub). |
| `8889` / `8189` | HTTP + UDP/TCP | All interfaces | WebRTC preview (`~0.2s`) & WHIP publish. |
| `8888` | HTTP (LL-HLS) | All interfaces | Universal Low-Latency HLS preview (`~2s`, AAC-compatible). |

### Remote IP Cameras Without Port Forwarding (Tailscale Subnet Router)
To pull IP cameras from a remote location without placing a server on-site or opening router ports:
1. Enable **Tailscale** on an OpenWrt/GL.iNet router at the remote site with **Subnet Routing** enabled (advertising the camera LAN, e.g. `192.168.8.0/24`).
2. Assign static DHCP leases to the IP cameras and approve the subnet route in the Tailscale admin console.
3. On your studio host running Tailscale + Trilby Hub, add the camera directly by its remote LAN IP:
   ```bash
   trilby hub add cam_remote "rtsp://admin:PASS@192.168.8.50:554/stream1" --retention 7d
   ```

---

## 5. Troubleshooting Reference

- **WebRTC preview shows `peer connection closed`:**
  - Verify OBS is using **Opus** audio and **`B-Frames: 0`** (WebRTC does not support AAC or B-frames). Alternatively, click **HLS** (`:8888`), which works with standard AAC + B-frames.
  - When accessing from the same host, use `127.0.0.1` / `localhost` so Fedora `firewalld` does not block UDP `8189`.
- **`Trilby Clean Mic` missing in browser or Flatpak OBS after `trilby mic on`:**
  - Restart the Flatpak application once so it reconnects to the restarted PipeWire daemon. In OBS, use **Audio Input Capture (PulseAudio)**.
- **`trilby clip --clean-audio` cuts out distant voices:**
  - Default `--atten 85` is tuned for close microphones. Lower attenuation for noisy/ambient scenes: `--clean-audio --atten 15`.
- **`trilby hub relay start <name>` exits immediately:**
  - Confirm the source stream (e.g. `cam1`) is currently **LIVE** in `trilby hub status`, verify the RTMP URL + stream key, and inspect `~/.config/trilby/hub/relays/<name>.log`.
- **Hardware encoding fails on dual-GPU workstations:**
  - Run `trilby check` to see which `/dev/dri/renderD*` node supports VA-API H.264/HEVC encoding and select that specific device in OBS/FFmpeg.
