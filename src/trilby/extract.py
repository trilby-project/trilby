"""Extract clean audio tracks from video files via FFmpeg."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys

FORMAT_CODECS: dict[str, list[str]] = {
    "wav": ["-acodec", "pcm_s16le", "-ar", "48000"],
    "mp3": ["-acodec", "libmp3lame", "-b:a", "192k", "-ar", "48000"],
    "opus": ["-acodec", "libopus", "-b:a", "128k", "-ar", "48000"],
    "flac": ["-acodec", "flac", "-ar", "48000"],
}


def run_extract(
    input_file: str,
    fmt: str = "wav",
    output_path: str | None = None,
    start: str | None = None,
    duration: str | None = None,
    mono: bool = False,
) -> int:
    """Extract the audio track from a media file into wav, mp3, opus, or flac."""
    if fmt not in FORMAT_CODECS:
        print(f"ERROR: Unsupported format '{fmt}'. Choose from: {', '.join(FORMAT_CODECS)}", file=sys.stderr)
        return 1

    src = Path(input_file).expanduser().resolve()
    if not src.is_file():
        print(f"ERROR: File not found: '{input_file}'", file=sys.stderr)
        return 1

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        print("ERROR: 'ffmpeg' is not installed.", file=sys.stderr)
        return 1

    out = Path(output_path).expanduser().resolve() if output_path else src.with_suffix(f".{fmt}")
    if out == src:
        out = src.with_name(f"{src.stem}_extracted.{fmt}")
    out.parent.mkdir(parents=True, exist_ok=True)

    cmd = [ffmpeg_bin, "-y", "-v", "warning", "-stats"]
    if start is not None:
        cmd.extend(["-ss", str(start)])
    if duration is not None:
        cmd.extend(["-t", str(duration)])
    cmd.extend(["-i", str(src), "-vn"])
    cmd.extend(FORMAT_CODECS[fmt])
    if mono:
        cmd.extend(["-ac", "1"])
    cmd.append(str(out))

    print(f"==> Extracting audio ({fmt}, 48 kHz{', mono' if mono else ''}) -> {out}")
    res = subprocess.run(cmd, check=False)
    if res.returncode == 0:
        print(f"Audio extracted to: {out}")
    return res.returncode
