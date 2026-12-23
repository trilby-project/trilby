"""Shared FFmpeg encoder selection & verified binary download helpers for Trilby."""

from __future__ import annotations

import functools
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import urllib.request

_ENC_LINE_RE = re.compile(r"^\s*[VAS][A-Z\.]{5}\s+([A-Za-z0-9_-]+)\s+")


@functools.lru_cache(maxsize=4)
def get_ffmpeg_encoders(ffmpeg_bin: str = "ffmpeg") -> frozenset[str]:
    """Return the set of encoder names compiled into the given FFmpeg binary."""
    resolved = shutil.which(ffmpeg_bin) or ffmpeg_bin
    try:
        res = subprocess.run(
            [resolved, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return frozenset()
    if res.returncode != 0:
        return frozenset()
    found: set[str] = set()
    for line in res.stdout.splitlines():
        m = _ENC_LINE_RE.match(line)
        if m:
            found.add(m.group(1))
    return frozenset(found)


def select_h264_video_args(ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """Select compatible H.264 encoder flags (RPM Fusion libx264 or Fedora ffmpeg-free libopenh264)."""
    encs = get_ffmpeg_encoders(ffmpeg_bin)
    if not encs or "libx264" in encs:
        return ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p"]
    if "libopenh264" in encs:
        return ["-c:v", "libopenh264", "-b:v", "6M", "-pix_fmt", "yuv420p"]
    return ["-c:v", "mpeg4", "-q:v", "3", "-pix_fmt", "yuv420p"]


def default_audio_extension(ffmpeg_bin: str = "ffmpeg") -> str:
    """Return '.mp3' when libmp3lame is available, otherwise '.m4a' (AAC on ffmpeg-free)."""
    encs = get_ffmpeg_encoders(ffmpeg_bin)
    if not encs or "libmp3lame" in encs:
        return ".mp3"
    return ".m4a"


def resolve_audio_output_path(out_path: Path, ffmpeg_bin: str = "ffmpeg") -> tuple[Path, bool]:
    """Rewrite `.mp3` output path to `.m4a` when `libmp3lame` is absent (e.g. Fedora `ffmpeg-free`).

    Returns `(effective_path, was_rewritten)`.
    """
    if out_path.suffix.lower() == ".mp3":
        encs = get_ffmpeg_encoders(ffmpeg_bin)
        if encs and "libmp3lame" not in encs:
            return out_path.with_suffix(".m4a"), True
    return out_path, False


def select_audio_encode_args(out_path: Path, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """Return FFmpeg audio codec flags matching `out_path` extension."""
    ext = out_path.suffix.lower()
    encs = get_ffmpeg_encoders(ffmpeg_bin)
    if ext == ".wav":
        return ["-acodec", "pcm_s16le", "-ar", "48000"]
    if ext == ".flac":
        return ["-acodec", "flac", "-ar", "48000"]
    if ext in {".opus", ".ogg"}:
        return ["-acodec", "libopus", "-b:a", "128k", "-ar", "48000"]
    if ext in {".m4a", ".aac", ".mp4"}:
        return ["-acodec", "aac", "-b:a", "192k", "-ar", "48000"]
    if not encs or "libmp3lame" in encs:
        return ["-acodec", "libmp3lame", "-b:a", "192k", "-ar", "48000"]
    return ["-acodec", "aac", "-b:a", "192k", "-ar", "48000"]


def download_verified_binary(
    url: str,
    dest: Path,
    expected_sha256: str | None = None,
    executable: bool = True,
) -> None:
    """Atomically download a binary to `dest` and verify its mandatory SHA-256 digest."""
    if not expected_sha256 or not expected_sha256.strip():
        raise ValueError(
            f"Refusing to download '{dest.name}' without a verified expected SHA-256 digest."
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        hasher = hashlib.sha256()
        with urllib.request.urlopen(url, timeout=60.0) as resp, os.fdopen(fd, "wb") as out_f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                hasher.update(chunk)
                out_f.write(chunk)
            out_f.flush()
            os.fsync(out_f.fileno())

        actual = hasher.hexdigest().lower()
        if actual != expected_sha256.strip().lower():
            raise ValueError(
                f"SHA-256 mismatch for {dest.name}: expected {expected_sha256}, got {actual}"
            )

        mode = 0o755 if executable else 0o644
        tmp_path.chmod(mode if not executable else (mode | stat.S_IXUSR))
        os.replace(tmp_path, dest)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
