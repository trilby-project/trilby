"""Vertical 9:16 (1080x1920) clip generator for Shorts, Reels, and TikTok.

Combines FFmpeg framing ('crop' or 'blur'), optional DeepFilterNet audio cleanup,
and optional vertical safe-zone animated .ass subtitles via faster-whisper.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from trilby.audio import run_audio
from trilby.encoders import select_h264_video_args
from trilby.transcribe import _escape_ffmpeg_filter_path, build_ass, run_transcribe


def _build_layout_filter(
    layout: str,
    ass_path: Path | None = None,
    sharpen: float | None = None,
) -> tuple[str, str]:
    """Return (ffmpeg_flag, filter_expr) for 1080x1920 vertical video with optional .ass burn.

    When `sharpen` is None, defaults to 0.35 (Contrast Adaptive Sharpening) for `crop`
    (which upscales 607x1080 -> 1080x1920) and 0.0 for `blur`.
    """
    ass_suffix = f",ass={_escape_ffmpeg_filter_path(ass_path)}" if ass_path else ""
    strength = (0.35 if layout == "crop" else 0.0) if sharpen is None else max(0.0, min(1.0, float(sharpen)))
    cas_suffix = f",cas=strength={strength:.2f}" if strength > 0.0 else ""

    if layout == "blur":
        # Downscale background 4x before Gaussian blur -> identical visual blur at ~4x lower CPU cost
        expr = (
            "[0:v]split=2[bg][fg];"
            "[bg]scale=270:480:force_original_aspect_ratio=increase,"
            "crop=270:480,gblur=sigma=7,eq=brightness=-0.08,scale=1080:1920:flags=bilinear[bgf];"
            f"[fg]scale=1080:1920:force_original_aspect_ratio=decrease:flags=lanczos{cas_suffix}[fgf];"
            f"[bgf][fgf]overlay=(W-w)/2:(H-h)/2,setsar=1{ass_suffix}[vout]"
        )
        return "-filter_complex", expr

    # Default: 'crop' (center fill 1080x1920 with Lanczos scaling + optional CAS edge sharpening)
    expr = (
        "scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop=1080:1920{cas_suffix},setsar=1{ass_suffix}"
    )
    return "-vf", expr


def _safe_tag(value: str | None) -> str:
    if not value:
        return "0"
    return str(value).replace(":", "-").replace(".", "_")


def run_clip(
    input_file: str,
    start: str | None = None,
    duration: str | None = None,
    layout: str = "crop",
    output_path: str | None = None,
    subs: bool = False,
    lang: str = "es",
    model: str = "small",
    max_words: int = 3,
    clean_audio: bool = False,
    audio_tone: str = "natural",
    atten_lim: int = 85,
    sharpen: float | None = None,
) -> int:
    """Cut a segment and export a 1080x1920 (9:16) vertical MP4 clip."""
    src = Path(input_file).expanduser().resolve()
    if not src.is_file():
        print(f"ERROR: File not found: '{input_file}'", file=sys.stderr)
        return 1

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        print("ERROR: 'ffmpeg' is not installed.", file=sys.stderr)
        return 1

    if output_path:
        out = Path(output_path).expanduser().resolve()
    else:
        tag = _safe_tag(start)
        out = src.with_name(f"{src.stem}_clip_{tag}s.mp4")
    if out == src:
        print("ERROR: Output path cannot overwrite the input video.", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="trilby-clip-") as tmp_str:
        tmp = Path(tmp_str)

        # Step 1: Extract exact segment (or reuse full clip) into temp audio/video if needed
        # Doing a fast audio extraction for clean-audio / transcribe avoids double-encoding video!
        audio_input_for_final: Path | None = None
        ass_file: Path | None = None

        trim_args: list[str] = []
        if start is not None:
            trim_args.extend(["-ss", str(start)])
        if duration is not None:
            trim_args.extend(["-t", str(duration)])

        if clean_audio:
            print(f"==> [clip] Cleaning clip audio with DeepFilterNet (tone={audio_tone}, atten={atten_lim} dB)...")
            # Output lossless WAV so final MP4 encode only compresses to AAC once (zero MP3->AAC double loss)
            cleaned_wav = tmp / "cleaned.wav"
            rc = run_audio(
                input_file=str(src),
                tone=audio_tone,
                output_path=str(cleaned_wav),
                start=start,
                duration=duration,
                atten_lim=atten_lim,
                keep_video=False,
            )
            if rc != 0:
                return rc
            audio_input_for_final = cleaned_wav

        if subs:
            # Transcribe either the cleaned audio or a temporary cut WAV of the segment
            if audio_input_for_final is not None:
                transcribe_src = audio_input_for_final
            else:
                transcribe_src = tmp / "seg_audio.wav"
                print("==> [clip] Extracting segment audio for transcription...")
                res_a = subprocess.run(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-v",
                        "error",
                        *trim_args,
                        "-i",
                        str(src),
                        "-vn",
                        "-acodec",
                        "pcm_s16le",
                        "-ar",
                        "16000",
                        "-ac",
                        "1",
                        str(transcribe_src),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if res_a.returncode != 0:
                    if res_a.stderr:
                        print(res_a.stderr.strip(), file=sys.stderr)
                    return res_a.returncode

            seg_json = tmp / "segments.json"
            print(f"==> [clip] Transcribing segment ({lang}, model={model})...")
            rc = run_transcribe(
                input_file=str(transcribe_src),
                lang=lang,
                model=model,
                json_path=str(seg_json),
            )
            if rc != 0:
                return rc

            try:
                segments = json.loads(seg_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                print(f"ERROR reading transcription JSON: {exc}", file=sys.stderr)
                return 1
            ass_file = tmp / "vertical.ass"
            ass_file.write_text(
                build_ass(
                    segments,
                    max_words=max_words,
                    play_res=(1080, 1920),
                    font_size=76,
                    margin_v=340,
                ),
                encoding="utf-8",
            )
            print(f"==> [clip] Built vertical safe-zone .ass subtitles ({max_words} words/block).")

        # Step 2: Single-pass 1080x1920 video encode (+ optional .ass burn + optional cleaned audio)
        # Run with cwd=tmp and relative Path("vertical.ass") so special chars in TMPDIR never break libass
        rel_ass = Path("vertical.ass") if ass_file is not None else None
        flag, filter_expr = _build_layout_filter(layout, rel_ass, sharpen=sharpen)
        cmd = [ffmpeg_bin, "-y", "-v", "warning", "-stats", *trim_args, "-i", str(src)]

        if audio_input_for_final is not None:
            cmd.extend(["-i", str(audio_input_for_final)])

        cmd.extend([flag, filter_expr])

        if flag == "-filter_complex":
            cmd.extend(["-map", "[vout]"])
        else:
            cmd.extend(["-map", "0:v:0"])

        if audio_input_for_final is not None:
            cmd.extend(["-map", "1:a:0"])
        else:
            cmd.extend(["-map", "0:a:0?"])

        video_args = select_h264_video_args(ffmpeg_bin)
        cmd.extend([
            *video_args,
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            "-shortest",
            str(out),
        ])

        print(f"==> [clip] Rendering 1080x1920 ({layout}) -> {out}")
        res = subprocess.run(cmd, cwd=str(tmp), capture_output=True, text=True, check=False)
        if res.returncode != 0 and res.stderr:
            print(res.stderr.strip(), file=sys.stderr)
        if res.returncode == 0:
            print(f"Vertical clip saved to: {out}")
        return res.returncode
