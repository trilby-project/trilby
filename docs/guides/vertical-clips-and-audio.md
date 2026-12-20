> **English** | [Español](vertical-clips-and-audio.es.md)

# Guide: Clean Live Mic, Voice Cleanup, Subtitles & Vertical Shorts

Step-by-step workflow for **`trilby mic`**, **`trilby audio`**, **`trilby transcribe`**, and **`trilby clip`**.

---

## 1. Live Clean Virtual Microphone (`trilby mic`)
Removes keyboard clicks, fans, and room hum in real time across OBS, Discord, Zoom, and browsers on PipeWire:

```bash
# Clean voice only (no EQ)
trilby mic on

# Clean voice + warm broadcast EQ (inspired by Shure SM7B)
trilby mic on --tone warm
trilby mic on --tone radio

# Check status or disable
trilby mic status
trilby mic off
```
Select **`Trilby Clean Mic`** in OBS (PulseAudio input source) or your browser/call app.

---

## 2. Post-Production Voice Cleanup (`trilby audio`)
Install DeepFilterNet once (~35 MB native Rust binary, no PyTorch):
```bash
trilby audio --install-env
```
Clean a video or audio file:
```bash
# Default 'natural' broadcast preset (-16 LUFS) -> video_natural.mp3
trilby audio "/home/user/Videos/video.mp4"

# Keep video untouched (no video re-encode) -> video_natural.mp4
trilby audio "/home/user/Videos/video.mp4" --keep-video

# Compare all 4 tone presets on a 15s sample
trilby audio "/home/user/Videos/video.mp4" --tone compare -s 0 -t 15

# Gentle noise reduction for loud/distant ambient recordings (e.g. sports/outdoors)
trilby audio "/home/user/Videos/video.mp4" --atten 15 --tone natural
```

---

## 3. Local Transcription & Animated Subtitles (`trilby transcribe`)
Install the isolated `faster-whisper` environment once:
```bash
trilby transcribe --install-env
```
Generate word-timed `.json` + animated `.ass` subtitles (or burn directly into MP4):
```bash
trilby transcribe "/home/user/Videos/video.mp4" --lang en
trilby transcribe "/home/user/Videos/video.mp4" --lang en --burn
```

---

## 4. Vertical 9:16 Shorts / Reels (`trilby clip`)
Cut any segment into a `1080×1920` vertical MP4 in a single video encode pass:

```bash
# Center-cropped vertical clip with cleaned voice and animated vertical subtitles
trilby clip "/home/user/Videos/video.mp4" -s 120 -t 35 --layout crop --clean-audio --subs

# Full 16:9 frame over blurred background (ideal for tutorials/slides)
trilby clip "/home/user/Videos/video.mp4" -s 120 -t 35 --layout blur --clean-audio --subs

# Fine-tune ambient audio attenuation or crop edge sharpening (0.0 - 1.0)
trilby clip "/home/user/Videos/video.mp4" -s 0 -t 25 --clean-audio --atten 20 --sharpen 0.5 --subs
```
