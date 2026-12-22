"""CLI entry point for Trilby."""

from __future__ import annotations

import argparse
import json
import sys

from trilby import __version__
from trilby.audio import install_audio_env, run_audio
from trilby.check import CheckResult, run_check
from trilby.clip import run_clip
from trilby.cockpit_plugin import cockpit_install, cockpit_status, cockpit_uninstall
from trilby.extract import run_extract
from trilby.hub import (
    hub_add_camera,
    hub_add_usb,
    hub_cameras,
    hub_clear_markers,
    hub_clip_marker,
    hub_list_dirs,
    hub_mark,
    hub_markers,
    hub_record,
    hub_relay_add,
    hub_relay_list,
    hub_relay_remove,
    hub_relay_start,
    hub_relay_stop,
    hub_remove_camera,
    hub_remove_marker,
    hub_set_recordings_dir,
    hub_set_segment,
    hub_status,
    hub_stop,
    hub_transcribe_marker_cli,
    hub_ui,
    hub_up,
    hub_urls,
    hub_usb_list,
    hub_usb_remove,
    hub_usb_start,
    hub_usb_stop,
)
from trilby.mcp import serve_stdio
from trilby.mic import install_mic_plugin, mic_off, mic_on, mic_status
from trilby.transcribe import install_transcribe_env, run_transcribe

_COLORS = {
    "OK": "\033[32m",
    "WARN": "\033[33m",
    "FAIL": "\033[31m",
    "INFO": "\033[36m",
    "RESET": "\033[0m",
    "BOLD": "\033[1m",
    "DIM": "\033[2m",
}

_BADGES = {
    "OK": "[ OK ]",
    "WARN": "[WARN]",
    "FAIL": "[FAIL]",
    "INFO": "[INFO]",
}


def _use_color() -> bool:
    return sys.stdout.isatty()


def _print_report(results: list[CheckResult]) -> None:
    color = _use_color()
    bold = _COLORS["BOLD"] if color else ""
    dim = _COLORS["DIM"] if color else ""
    reset = _COLORS["RESET"] if color else ""

    print(f"{bold}Trilby Check v{__version__}{reset} — Audiovisual & broadcast diagnostics")
    print("=" * 68)

    current_cat = None
    counts = {"OK": 0, "WARN": 0, "FAIL": 0, "INFO": 0}

    for item in results:
        counts[item.status] += 1
        if item.category != current_cat:
            current_cat = item.category
            print(f"\n{bold}{current_cat}{reset}")

        c = _COLORS[item.status] if color else ""
        badge = _BADGES[item.status]
        print(f"  {c}{badge}{reset} {bold}{item.name}:{reset} {item.detail}")
        if item.fix:
            print(f"         {dim}→ {item.fix}{reset}")

    print("\n" + "=" * 68)
    print(
        f"Summary: {counts['OK']} OK · {counts['WARN']} WARN · "
        f"{counts['FAIL']} FAIL · {counts['INFO']} INFO"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="trilby",
        description="Trilby — Open audiovisual engineering CLI for Fedora and the RPM ecosystem.",
    )
    parser.add_argument(
        "--version", action="version", version=f"trilby {__version__}"
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # trilby check
    check_parser = subparsers.add_parser(
        "check",
        help="Run read-only system diagnostics for audiovisual production and broadcast.",
    )
    check_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output diagnostics as structured JSON.",
    )

    # trilby transcribe
    tr_parser = subparsers.add_parser(
        "transcribe",
        help="Transcribe audio/video locally with word-level timestamps and animated .ass subtitles (faster-whisper).",
    )
    tr_parser.add_argument(
        "input",
        nargs="?",
        help="Path to input audio/video file (or an existing Trilby .json to regenerate .ass/.srt).",
    )
    tr_parser.add_argument(
        "--lang",
        default="es",
        help="Spoken language ISO code, e.g. es, en, pt (default: es).",
    )
    tr_parser.add_argument(
        "--model",
        default="small",
        help="Whisper model: tiny, base, small, medium, turbo, large-v3 (default: small).",
    )
    tr_parser.add_argument(
        "--device",
        default="cpu",
        help="Inference device: cpu, cuda, auto (default: cpu).",
    )
    tr_parser.add_argument(
        "--compute-type",
        default="int8",
        dest="compute_type",
        help="Compute precision: int8, float16, float32 (default: int8).",
    )
    tr_parser.add_argument(
        "--srt",
        help="Optional output path for static .srt subtitles.",
    )
    tr_parser.add_argument(
        "--json",
        dest="json_out",
        help="Optional output path for word-level timestamp JSON.",
    )
    tr_parser.add_argument(
        "--ass",
        help="Optional output path for animated word-highlight .ass subtitles.",
    )
    tr_parser.add_argument(
        "--max-words",
        type=int,
        default=5,
        dest="max_words",
        help="Maximum words per subtitle block in .ass (default: 5).",
    )
    tr_parser.add_argument(
        "--burn",
        nargs="?",
        const="__AUTO__",
        default=None,
        metavar="OUTPUT_VIDEO",
        help="Burn .ass subtitles into a new MP4 in one step (default: <video>_subs.mp4).",
    )
    tr_parser.add_argument(
        "--install-env",
        action="store_true",
        help="Install isolated faster-whisper runtime (uv + Python 3.12 + av<17).",
    )

    # trilby audio
    aud_parser = subparsers.add_parser(
        "audio",
        help="Clean voice noise locally (DeepFilterNet) with FFmpeg broadcast tone presets.",
    )
    aud_parser.add_argument(
        "input",
        nargs="?",
        help="Path to input audio or video file.",
    )
    aud_parser.add_argument(
        "--tone",
        choices=("raw", "natural", "warm", "radio", "compare"),
        default="natural",
        help="Tone preset: raw, natural (default), warm, radio, or compare (renders all 4).",
    )
    aud_parser.add_argument(
        "-o",
        "--output",
        help="Optional output path (default: <input>_<tone>.mp3, or .mp4 with --keep-video).",
    )
    aud_parser.add_argument(
        "-s",
        "--start",
        help="Optional start offset in seconds (e.g. 0 or 12.5).",
    )
    aud_parser.add_argument(
        "-t",
        "--duration",
        help="Optional clip duration in seconds (e.g. 15).",
    )
    aud_parser.add_argument(
        "--atten",
        type=int,
        default=85,
        dest="atten_lim",
        help="DeepFilterNet maximum noise attenuation limit in dB (default: 85).",
    )
    aud_parser.add_argument(
        "--keep-video",
        action="store_true",
        dest="keep_video",
        help="For video inputs, remux cleaned audio back into an MP4.",
    )
    aud_parser.add_argument(
        "--install-env",
        action="store_true",
        dest="install_audio",
        help="Download standalone DeepFilterNet native binary (Linux x86_64, ~35 MB).",
    )

    # trilby extract
    ext_parser = subparsers.add_parser(
        "extract",
        help="Extract a clean 48 kHz audio track from any video file (wav, mp3, opus, flac).",
    )
    ext_parser.add_argument(
        "input",
        help="Path to input video or media file.",
    )
    ext_parser.add_argument(
        "-f",
        "--format",
        choices=("wav", "mp3", "opus", "flac"),
        default="wav",
        dest="fmt",
        help="Output audio format: wav (default, 48 kHz PCM), mp3, opus, or flac.",
    )
    ext_parser.add_argument(
        "-o",
        "--output",
        help="Optional output path (default: <input>.<format> alongside the input file).",
    )
    ext_parser.add_argument(
        "-s",
        "--start",
        help="Optional start offset in seconds (e.g. 0 or 12.5).",
    )
    ext_parser.add_argument(
        "-t",
        "--duration",
        help="Optional clip duration in seconds (e.g. 15).",
    )
    ext_parser.add_argument(
        "--mono",
        action="store_true",
        help="Downmix extracted audio to mono (1 channel).",
    )

    # trilby mic
    mic_parser = subparsers.add_parser(
        "mic",
        help="Manage the real-time 'Trilby Clean Mic' virtual PipeWire source (DeepFilterNet LADSPA).",
    )
    mic_parser.add_argument(
        "action",
        choices=("on", "off", "status", "install"),
        help="Action: on (enable virtual mic), off (disable), status, or install (download LADSPA plugin).",
    )
    mic_parser.add_argument(
        "--atten",
        type=int,
        default=85,
        dest="atten_lim",
        help="DeepFilterNet maximum attenuation limit in dB for 'on' (default: 85).",
    )
    mic_parser.add_argument(
        "--tone",
        choices=("raw", "warm", "radio"),
        default="raw",
        help="Optional native PipeWire EQ curve after DeepFilterNet: raw (default), warm, or radio (SM7B-inspired).",
    )

    # trilby mcp
    subparsers.add_parser(
        "mcp",
        help="Start the zero-dependency MCP (Model Context Protocol) server over stdio for AI agents.",
    )

    # trilby hub
    hub_parser = subparsers.add_parser(
        "hub",
        help="Manage Trilby Hub broadcast ingest & native fMP4 recording over MediaMTX.",
    )
    hub_sub = hub_parser.add_subparsers(dest="hub_action", required=True)

    hub_up_p = hub_sub.add_parser("up", help="Generate mediamtx.yml and start MediaMTX.")
    hub_up_p.add_argument(
        "--runtime",
        choices=("auto", "podman", "native"),
        default=None,
        help="Execution backend: auto (default), podman (rootless container), or native (host binary).",
    )
    hub_up_p.add_argument(
        "--recordings-dir",
        dest="recordings_dir",
        help="Directory for native fMP4 recordings (default: ~/Vídeos/TrilbyHub or ~/Videos/TrilbyHub).",
    )
    hub_up_p.add_argument(
        "--segment",
        default=None,
        help="fMP4 recording segment duration (default: saved setting or 10m).",
    )
    hub_up_p.add_argument(
        "--retention",
        default=None,
        help="Default disk retention for recordings, e.g. 24h, 7d, or 0s to keep forever (default: 0s).",
    )

    hub_add_p = hub_sub.add_parser(
        "add",
        help="Add an IP camera or pull source (RTSP/SRT/RTMP/HTTP) and hot-load into MediaMTX.",
    )
    hub_add_p.add_argument("name", help="Camera/stream path name (e.g. cam_patio).")
    hub_add_p.add_argument("source", help="Source URL (e.g. rtsp://user:pass@192.168.0.50:554/stream1).")
    hub_add_p.add_argument(
        "--retention",
        default="0s",
        help="Auto-delete recordings older than this duration, e.g. 24h, 7d, or 0s (default: 0s).",
    )
    hub_add_p.add_argument(
        "--record",
        action="store_true",
        help="Continuously record this camera in crash-resilient fMP4.",
    )
    hub_add_p.add_argument(
        "--always-on",
        action="store_true",
        dest="always_on",
        help="Keep pulling the camera continuously even when no viewers are connected.",
    )

    hub_rm_p = hub_sub.add_parser("remove", help="Remove a configured IP camera and unload from MediaMTX.")
    hub_rm_p.add_argument("name", help="Camera/stream path name to remove.")

    hub_cams_p = hub_sub.add_parser("cameras", help="List configured IP cameras and their live status.")
    hub_cams_p.add_argument("--json", action="store_true", dest="cams_json", help="Output cameras as JSON.")

    hub_cp_p = hub_sub.add_parser(
        "cockpit",
        help="Install, uninstall, or check the native Fedora/RHEL Cockpit tab for Trilby Hub.",
    )
    hub_cp_p.add_argument(
        "cockpit_action",
        choices=("install", "uninstall", "status"),
        help="Action: install, uninstall, or status.",
    )
    hub_cp_p.add_argument(
        "--system",
        action="store_true",
        help="Install/uninstall system-wide in /usr/share/cockpit/trilby-hub (requires sudo).",
    )

    hub_st_p = hub_sub.add_parser("status", help="Show MediaMTX API status and active streams.")
    hub_st_p.add_argument("--json", action="store_true", dest="hub_json", help="Output status as JSON.")

    hub_urls_p = hub_sub.add_parser("urls", help="Print ready-to-copy SRT, RTSP, RTMP and WebRTC URLs.")
    hub_urls_p.add_argument("stream", nargs="?", default="cam1", help="Stream name (default: cam1).")

    hub_rec_p = hub_sub.add_parser("record", help="Toggle native fMP4 recording on a stream via API :9997.")
    hub_rec_p.add_argument("stream", help="Stream path name (e.g. cam1, vivo).")
    hub_rec_p.add_argument("state", choices=("on", "off"), help="Turn recording on or off.")

    hub_seg_p = hub_sub.add_parser(
        "segment",
        help="Set fMP4 recording block duration live (e.g. 5m, 10m, 15m, 30m, 1h).",
    )
    hub_seg_p.add_argument("duration", help="Block duration (e.g. 5m, 10m, 15m, 30m, 1h).")

    hub_mark_p = hub_sub.add_parser(
        "mark",
        help="Drop a live cue marker on a recording stream for fast `trilby clip` extraction.",
    )
    hub_mark_p.add_argument("stream", help="Stream path name (e.g. cam1, pgm).")
    hub_mark_p.add_argument("label", nargs="?", default="", help="Optional event note (e.g. 'Goal', 'Key quote').")
    hub_mark_p.add_argument(
        "--pre-roll",
        type=int,
        default=15,
        dest="pre_roll",
        help="Seconds before the marked moment to start the clip (default: 15).",
    )
    hub_mark_p.add_argument(
        "--duration",
        type=int,
        default=30,
        dest="mark_duration",
        help="Suggested clip duration in seconds (default: 30).",
    )

    hub_marks_p = hub_sub.add_parser("markers", help="List, remove, or clear saved live cue markers.")
    hub_marks_p.add_argument("--stream", default=None, help="Filter by stream name.")
    hub_marks_p.add_argument("--json", action="store_true", dest="markers_json", help="Output markers as JSON.")
    hub_marks_p.add_argument("--remove", default=None, dest="remove_marker_id", help="Remove a marker by ID.")
    hub_marks_p.add_argument("--clear", action="store_true", dest="clear_markers", help="Clear all markers (or for --stream).")

    hub_clip_p = hub_sub.add_parser("clip", help="Render a vertical 9:16 clip directly from a saved cue marker ID.")
    hub_clip_p.add_argument("marker_id", help="Cue marker ID (from `trilby hub markers`).")
    hub_clip_p.add_argument("--layout", choices=("crop", "blur"), default="crop", help="Vertical layout (default: crop).")
    hub_clip_p.add_argument("--subs", action="store_true", help="Burn animated vertical .ass subtitles.")
    hub_clip_p.add_argument("--clean-audio", action="store_true", dest="hub_clip_clean", help="Clean voice audio with DeepFilterNet.")

    hub_rdir_p = hub_sub.add_parser("recordings-dir", help="Set and persist the fMP4 recordings destination folder.")
    hub_rdir_p.add_argument("path", help="Target directory path (created if it does not exist).")

    hub_trm_p = hub_sub.add_parser("transcribe", help="Transcribe a saved cue marker segment (.srt, .ass, .json).")
    hub_trm_p.add_argument("marker_id", help="Cue marker ID (from `trilby hub markers`).")
    hub_trm_p.add_argument("--lang", default="es", help="Language code (default: es).")
    hub_trm_p.add_argument("--model", default="small", help="Whisper model (default: small).")

    hub_lsd_p = hub_sub.add_parser("ls-dirs", help="List directories as JSON (used by Cockpit folder picker).")
    hub_lsd_p.add_argument("path", nargs="?", default=None, help="Directory path to inspect.")

    hub_addusb_p = hub_sub.add_parser(
        "add-usb",
        help="Add a direct USB webcam or HDMI-to-USB capture card (V4L2 -> MediaMTX RTSP).",
    )
    hub_addusb_p.add_argument("name", help="Stream path name (e.g. cam_usb, hdmi1).")
    hub_addusb_p.add_argument("device", help="V4L2 device path (e.g. /dev/video0).")
    hub_addusb_p.add_argument("--size", default="1920x1080", help="Resolution WxH (default: 1920x1080).")
    hub_addusb_p.add_argument("--fps", type=int, default=30, help="Framerate (default: 30).")
    hub_addusb_p.add_argument(
        "--format",
        default="mjpeg",
        dest="usb_format",
        choices=("mjpeg", "yuyv", "yuyv422", "nv12", "h264", "auto"),
        help="V4L2 pixel format (default: mjpeg).",
    )
    hub_addusb_p.add_argument(
        "--encoder",
        default="auto",
        choices=("auto", "vaapi", "nvenc", "cpu"),
        help="Video encoder (default: auto -> vaapi/nvenc/cpu).",
    )
    hub_addusb_p.add_argument("--bitrate", default="6000k", help="Target bitrate (default: 6000k).")
    hub_addusb_p.add_argument("--audio", default="none", help="PipeWire/Pulse audio source ('none', 'default', or source name).")
    hub_addusb_p.add_argument("--start", action="store_true", dest="usb_start_now", help="Start capturing immediately.")

    hub_usb_p = hub_sub.add_parser("usb", help="List, start, stop, or remove USB/HDMI capture feeds.")
    hub_usb_sub = hub_usb_p.add_subparsers(dest="usb_action", required=True)
    usb_ls = hub_usb_sub.add_parser("list", help="List detected /dev/video* devices and configured USB feeds.")
    usb_ls.add_argument("--json", action="store_true", dest="usb_json", help="Output as JSON.")
    usb_st = hub_usb_sub.add_parser("start", help="Start a configured USB/HDMI capture feed.")
    usb_st.add_argument("name", help="USB feed name.")
    usb_sp = hub_usb_sub.add_parser("stop", help="Stop a running USB/HDMI capture feed.")
    usb_sp.add_argument("name", help="USB feed name.")
    usb_rm = hub_usb_sub.add_parser("remove", help="Stop and remove a USB/HDMI capture feed.")
    usb_rm.add_argument("name", help="USB feed name.")

    hub_rel_p = hub_sub.add_parser(
        "relay",
        help="Manage RTMP multistream destinations (YouTube, Twitch, Cloudflare, Kick) via ffmpeg -c:v copy.",
    )
    hub_rel_sub = hub_rel_p.add_subparsers(dest="relay_action", required=True)

    rel_add = hub_rel_sub.add_parser("add", help="Save an RTMP destination.")
    rel_add.add_argument("name", help="Destination label (e.g. youtube, twitch, cloudflare).")
    rel_add.add_argument("stream", help="Source Hub stream name (e.g. cam1 or pgm).")
    rel_add.add_argument("url", help="Full RTMP URL including stream key (rtmp://... or rtmps://...).")
    rel_add.add_argument(
        "--audio-copy",
        action="store_true",
        dest="audio_copy",
        help="Copy audio without re-encoding to AAC (only if input is already AAC, not Opus).",
    )

    rel_start = hub_rel_sub.add_parser("start", help="Start streaming to a saved RTMP destination.")
    rel_start.add_argument("name", help="Destination label.")

    rel_stop = hub_rel_sub.add_parser("stop", help="Stop an active RTMP relay.")
    rel_stop.add_argument("name", help="Destination label.")

    rel_rm = hub_rel_sub.add_parser("remove", help="Stop and delete a saved RTMP destination.")
    rel_rm.add_argument("name", help="Destination label.")

    rel_ls = hub_rel_sub.add_parser("list", help="List configured RTMP destinations and live status.")
    rel_ls.add_argument("--json", action="store_true", dest="relay_json", help="Output relays as JSON.")

    hub_ui_p = hub_sub.add_parser("ui", help="Start the local Trilby Hub studio web UI.")
    hub_ui_p.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    hub_ui_p.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765).")

    hub_sub.add_parser("stop", help="Stop MediaMTX cleanly.")

    # trilby clip
    clip_parser = subparsers.add_parser(
        "clip",
        help="Cut a segment and export a 1080x1920 (9:16) vertical clip for Shorts, Reels, and TikTok.",
    )
    clip_parser.add_argument("input", help="Path to input video file.")
    clip_parser.add_argument("-s", "--start", help="Start offset in seconds (e.g. 120 or 01:30).")
    clip_parser.add_argument("-t", "--duration", help="Clip duration in seconds (e.g. 35).")
    clip_parser.add_argument(
        "--layout",
        choices=("crop", "blur"),
        default="crop",
        help="Vertical framing: 'crop' (center fill, default) or 'blur' (full 16:9 centered over blurred background).",
    )
    clip_parser.add_argument(
        "-o",
        "--output",
        help="Optional output path (default: <input>_clip_<start>s.mp4 alongside input).",
    )
    clip_parser.add_argument(
        "--subs",
        action="store_true",
        help="Transcribe segment and burn vertical safe-zone animated .ass subtitles.",
    )
    clip_parser.add_argument("--lang", default="es", help="Language ISO code for --subs (default: es).")
    clip_parser.add_argument("--model", default="small", help="Whisper model for --subs (default: small).")
    clip_parser.add_argument(
        "--max-words",
        type=int,
        default=3,
        dest="max_words",
        help="Max words per subtitle block when using --subs (default: 3).",
    )
    clip_parser.add_argument(
        "--clean-audio",
        action="store_true",
        dest="clean_audio",
        help="Clean clip audio with DeepFilterNet before rendering.",
    )
    clip_parser.add_argument(
        "--audio-tone",
        choices=("raw", "natural", "warm", "radio"),
        default="natural",
        dest="audio_tone",
        help="Tone preset for --clean-audio (default: natural).",
    )
    clip_parser.add_argument(
        "--atten",
        type=int,
        default=85,
        dest="clip_atten",
        help="DeepFilterNet attenuation limit in dB for --clean-audio (default: 85; use 10-20 for noisy/distant ambient audio).",
    )
    clip_parser.add_argument(
        "--sharpen",
        type=float,
        default=None,
        help="Contrast Adaptive Sharpening strength 0.0-1.0 (default: 0.35 for crop, 0.0 for blur; set 0 to disable).",
    )

    args = parser.parse_args(argv)

    if args.command == "check":
        results = run_check()
        if args.as_json:
            payload = {
                "version": __version__,
                "checks": [r.to_dict() for r in results],
            }
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            _print_report(results)

        has_fail = any(r.status == "FAIL" for r in results)
        return 1 if has_fail else 0

    if args.command == "transcribe":
        if args.install_env:
            return install_transcribe_env()
        if not args.input:
            tr_parser.error("Provide an input file or use --install-env.")
        return run_transcribe(
            input_file=args.input,
            lang=args.lang,
            model=args.model,
            compute_type=args.compute_type,
            device=args.device,
            srt_path=args.srt,
            json_path=args.json_out,
            ass_path=args.ass,
            max_words=args.max_words,
            burn=args.burn,
        )

    if args.command == "audio":
        if args.install_audio:
            return install_audio_env()
        if not args.input:
            aud_parser.error("Provide an input file or use --install-env.")
        return run_audio(
            input_file=args.input,
            tone=args.tone,
            output_path=args.output,
            start=args.start,
            duration=args.duration,
            atten_lim=args.atten_lim,
            keep_video=args.keep_video,
        )

    if args.command == "extract":
        return run_extract(
            input_file=args.input,
            fmt=args.fmt,
            output_path=args.output,
            start=args.start,
            duration=args.duration,
            mono=args.mono,
        )

    if args.command == "mic":
        if args.action == "install":
            return install_mic_plugin()
        if args.action == "on":
            return mic_on(atten_lim=args.atten_lim, tone=args.tone)
        if args.action == "off":
            return mic_off()
        return mic_status()

    if args.command == "mcp":
        return serve_stdio()

    if args.command == "hub":
        if args.hub_action == "up":
            return hub_up(
                runtime=args.runtime,
                recordings_dir=args.recordings_dir,
                segment_duration=args.segment,
                retention=args.retention,
            )
        if args.hub_action == "add":
            return hub_add_camera(
                name=args.name,
                source=args.source,
                retention=args.retention,
                record=args.record,
                on_demand=not args.always_on,
            )
        if args.hub_action == "remove":
            return hub_remove_camera(args.name)
        if args.hub_action == "cameras":
            return hub_cameras(as_json=args.cams_json)
        if args.hub_action == "cockpit":
            if args.cockpit_action == "install":
                return cockpit_install(system=args.system)
            if args.cockpit_action == "uninstall":
                return cockpit_uninstall(system=args.system)
            return cockpit_status()
        if args.hub_action == "status":
            return hub_status(as_json=args.hub_json)
        if args.hub_action == "urls":
            return hub_urls(args.stream)
        if args.hub_action == "record":
            return hub_record(args.stream, args.state)
        if args.hub_action == "segment":
            return hub_set_segment(args.duration)
        if args.hub_action == "mark":
            return hub_mark(
                stream=args.stream,
                label=args.label,
                pre_roll=args.pre_roll,
                duration=args.mark_duration,
            )
        if args.hub_action == "markers":
            if args.remove_marker_id:
                return hub_remove_marker(args.remove_marker_id)
            if args.clear_markers:
                return hub_clear_markers(stream=args.stream)
            return hub_markers(stream=args.stream, as_json=args.markers_json)
        if args.hub_action == "clip":
            return hub_clip_marker(
                marker_id=args.marker_id,
                layout=args.layout,
                subs=args.subs,
                clean_audio=args.hub_clip_clean,
            )
        if args.hub_action == "recordings-dir":
            return hub_set_recordings_dir(args.path)
        if args.hub_action == "transcribe":
            return hub_transcribe_marker_cli(marker_id=args.marker_id, lang=args.lang, model=args.model)
        if args.hub_action == "ls-dirs":
            return hub_list_dirs(args.path)
        if args.hub_action == "add-usb":
            return hub_add_usb(
                name=args.name,
                device=args.device,
                size=args.size,
                fps=args.fps,
                input_format=args.usb_format,
                encoder=args.encoder,
                bitrate=args.bitrate,
                audio=args.audio,
                start_now=args.usb_start_now,
            )
        if args.hub_action == "usb":
            if args.usb_action == "start":
                return hub_usb_start(args.name)
            if args.usb_action == "stop":
                return hub_usb_stop(args.name)
            if args.usb_action == "remove":
                return hub_usb_remove(args.name)
            return hub_usb_list(as_json=args.usb_json)
        if args.hub_action == "relay":
            if args.relay_action == "add":
                return hub_relay_add(
                    name=args.name,
                    stream=args.stream,
                    url=args.url,
                    audio_copy=args.audio_copy,
                )
            if args.relay_action == "start":
                return hub_relay_start(args.name)
            if args.relay_action == "stop":
                return hub_relay_stop(args.name)
            if args.relay_action == "remove":
                return hub_relay_remove(args.name)
            return hub_relay_list(as_json=args.relay_json)
        if args.hub_action == "ui":
            return hub_ui(host=args.host, port=args.port)
        if args.hub_action == "stop":
            return hub_stop()

    if args.command == "clip":
        return run_clip(
            input_file=args.input,
            start=args.start,
            duration=args.duration,
            layout=args.layout,
            output_path=args.output,
            subs=args.subs,
            lang=args.lang,
            model=args.model,
            max_words=args.max_words,
            clean_audio=args.clean_audio,
            audio_tone=args.audio_tone,
            atten_lim=args.clip_atten,
            sharpen=args.sharpen,
        )

    return 0
