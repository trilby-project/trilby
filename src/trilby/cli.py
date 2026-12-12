"""CLI entry point for Trilby."""

from __future__ import annotations

import argparse
import json
import sys

from trilby import __version__
from trilby.audio import install_audio_env, run_audio
from trilby.check import CheckResult, run_check
from trilby.extract import run_extract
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
        help="Download standalone DeepFilterNet native binary (Linux x86_64, ~20 MB).",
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

    # trilby mcp
    subparsers.add_parser(
        "mcp",
        help="Start the zero-dependency MCP (Model Context Protocol) server over stdio for AI agents.",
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
            return mic_on(atten_lim=args.atten_lim)
        if args.action == "off":
            return mic_off()
        return mic_status()

    if args.command == "mcp":
        return serve_stdio()

    return 0
