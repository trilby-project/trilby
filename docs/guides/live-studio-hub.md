> **English** | [Español](live-studio-hub.es.md)

# Guide: Live Broadcast, Multistreaming & IP Cameras with `trilby hub`

This guide walks through a complete live production workflow using **OBS Studio**, **Trilby Hub** (MediaMTX), **Cockpit**, **Multistreaming (RTMP)**, and **IP Cameras**.

---

## 1. Start Trilby Hub (choose your control panel)

### Option A — Inside Fedora / RHEL Cockpit (recommended on Fedora)
Install the native Cockpit tab once (no `sudo` required):
```bash
trilby hub cockpit install
```
Open **`https://localhost:9090/trilby-hub`**, click **Start Hub**, and you are online. You do **not** need to run `trilby hub ui` in a terminal.

### Option B — Standalone Web UI (any UNIX-like system / without Cockpit)
```bash
trilby hub ui
```
Open **`http://127.0.0.1:8765`** and click **Start Hub** (or run `trilby hub up` from the terminal).

---

## 2. Send video from OBS Studio to Trilby Hub

1. Open **OBS Studio → Settings → Stream**:
   - **Service:** `Custom...`
   - **Server:** `srt://127.0.0.1:8890?streamid=publish:cam1&pkt_size=1316`
   - **Stream Key:** *(leave empty)*
2. Open **OBS Studio → Settings → Output → Streaming**:
   - **Video Encoder:** Hardware H.264 (e.g. `QuickSync H.264` or `FFmpeg VA-API H.264`) with **`B-Frames: 0`**.
   - **Audio Encoder:** `Opus` (for instant `~0.2s` WebRTC preview) or `AAC` (works in `LL-HLS ~2s`).
3. Click **Start Streaming** in OBS.
4. `cam1` appears immediately as **LIVE** in **Studio & Streams** and in **Multiview Mosaic**.

---

## 3. Record crash-resilient `fMP4` blocks

1. In **Studio & Streams**, choose the **fMP4 block** duration (`5m`, `10m`, `15m`, `30m`, or `1h`):
   - Use **`10m` / `15m`** if you want to cut Shorts while the live show is still running.
   - Use **`30m` / `1h`** for fewer files when archiving for Kdenlive / Drift post-production.
2. Click **`REC (fMP4)`** next to `cam1` (or run `trilby hub record cam1 on`).
3. Files are saved to `~/Videos/TrilbyHub/cam1/` (or `~/Vídeos/TrilbyHub/cam1/`). Even on a power cut, `fMP4` loses at most ~1 second.

---

## 4. Multistream to YouTube, Twitch, Cloudflare Stream, or Kick

Trilby Hub pushes your live stream to one or more RTMP platforms simultaneously using `ffmpeg -c:v copy` (~0% video CPU) + AAC audio (works even when OBS sends Opus for WebRTC):

### From the Web UI or Cockpit
1. Open the **Multistream (RTMP)** tab.
2. Enter:
   - **Destination Name:** e.g. `youtube` (or `twitch`, `cloudflare`)
   - **Source Stream:** `cam1`
   - **RTMP Server URL + Stream Key:** e.g. `rtmp://a.rtmp.youtube.com/live2/xxxx-xxxx-xxxx`
3. Click **Add Destination**, then click **START LIVE** when `cam1` is live.
4. Repeat for a second platform to broadcast to multiple destinations at once.

### From the Terminal
```bash
trilby hub relay add youtube cam1 "rtmp://a.rtmp.youtube.com/live2/YOUR_KEY"
trilby hub relay add twitch cam1 "rtmp://live.twitch.tv/app/YOUR_KEY"

trilby hub relay start youtube
trilby hub relay start twitch
trilby hub relay list

trilby hub relay stop youtube
```

---

## 5. Add IP Cameras (RTSP / SRT) & Live Multiview

1. Open the **IP Cameras** tab (or use the CLI):
   ```bash
   trilby hub add cam_patio "rtsp://admin:PASSWORD@192.168.0.50:554/stream1" --retention 7d --record
   ```
   - `--retention 7d` automatically deletes recordings older than 7 days (`168h`). Use `0s` to keep forever.
   - `--record` continuously records in `fMP4` (automatically sets `sourceOnDemand: no`).
2. Open the **Multiview Mosaic** tab to watch all active OBS streams and IP cameras in a live `1×1`, `2×2`, or `3×3` grid.
