"""Local voice cleanup & broadcast tone processing for Trilby.

Engine: DeepFilterNet (native Rust binary, dual MIT / Apache-2.0) + FFmpeg tone presets:
  - raw:     DeepFilterNet only (no EQ, no compression).
  - natural: DeepFilterNet + highpass 70Hz + gentle compression + loudnorm (-16 LUFS).
  - warm:    DeepFilterNet + balanced body (+3.5 dB @ 120Hz, +1.5 dB @ 220Hz, -1.5 dB @ 4.5kHz) + loudnorm.
  - radio:   DeepFilterNet + strong broadcast warmth (+7 dB @ 120Hz, +2.5 dB @ 220Hz, -3 dB @ 4.5kHz) + loudnorm.
  - compare: generates all 4 tone presets on the same clip for fast A/B/C/D listening.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request

TRILBY_DATA_DIR = Path(
    os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
) / "trilby"
TRILBY_BIN_DIR = TRILBY_DATA_DIR / "bin"

DEEPFILTER_RELEASE_URL = (
    "https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/"
    "deep-filter-0.5.6-x86_64-unknown-linux-musl"
)

TONE_CHAINS: dict[str, str | None] = {
    "raw": None,
    "natural": (
        "highpass=f=70,"
        "acompressor=threshold=-20dB:ratio=2.5:attack=10:release=140:makeup=2dB,"
        "alimiter=limit=-1.5dB,"
        "loudnorm=I=-16:TP=-1.5:LRA=9"
    ),
    "warm": (
        "highpass=f=70,"
        "equalizer=f=120:t=q:w=0.9:g=3.5,"
        "equalizer=f=220:t=q:w=1.1:g=1.5,"
        "equalizer=f=4500:t=q:w=0.8:g=-1.5,"
        "acompressor=threshold=-18dB:ratio=3.2:attack=8:release=140:makeup=2.5dB,"
        "alimiter=limit=-1.5dB,"
        "loudnorm=I=-16:TP=-1.5:LRA=9"
    ),
    "radio": (
        "highpass=f=70,"
        "equalizer=f=120:t=q:w=0.9:g=7.0,"
        "equalizer=f=220:t=q:w=1.1:g=2.5,"
        "equalizer=f=4500:t=q:w=0.8:g=-3.0,"
        "acompressor=threshold=-18dB:ratio=4:attack=8:release=140:makeup=3dB,"
        "alimiter=limit=-1.5dB,"
        "loudnorm=I=-16:TP=-1.5:LRA=9"
    ),
}


def _find_deepfilter() -> Path | None:
    managed = TRILBY_BIN_DIR / "deep-filter"
    if managed.is_file() and os.access(managed, os.X_OK):
        return managed
    in_path = shutil.which("deep-filter")
    if in_path:
        return Path(in_path)
    legacy = Path.home() / ".local" / "bin" / "deep-filter"
    if legacy.is_file() and os.access(legacy, os.X_OK):
        return legacy
    return None


def install_audio_env() -> int:
    """Download the standalone DeepFilterNet Rust binary (Linux x86_64)."""
    TRILBY_BIN_DIR.mkdir(parents=True, exist_ok=True)
    dest = TRILBY_BIN_DIR / "deep-filter"
    print("==> Descargando binario nativo DeepFilterNet v0.5.6 (Linux x86_64)...")
    try:
        urllib.request.urlretrieve(DEEPFILTER_RELEASE_URL, dest)
        dest.chmod(dest.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except Exception as exc:
        print(f"ERROR descargando DeepFilterNet: {exc}", file=sys.stderr)
        return 1
    print(f"¡Listo! DeepFilterNet instalado en: {dest}")
    return 0


def _run_ffmpeg(args: list[str]) -> int:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        print("ERROR: 'ffmpeg' no está instalado.", file=sys.stderr)
        return 1
    res = subprocess.run([ffmpeg_bin, "-y", "-v", "error", *args], check=False)
    return res.returncode


def _trim_args(start: str | None, duration: str | None) -> list[str]:
    args: list[str] = []
    if start is not None:
        args.extend(["-ss", str(start)])
    if duration is not None:
        args.extend(["-t", str(duration)])
    return args


def _apply_tone_and_export(
    cleaned_wav: Path,
    src: Path,
    tone: str,
    out_path: Path,
    trim: list[str],
    start: str | None,
    keep_video: bool,
    tmp: Path,
) -> int:
    chain = TONE_CHAINS[tone]
    toned_wav = tmp / f"toned_{tone}.wav"

    if chain:
        rc = _run_ffmpeg(
            ["-i", str(cleaned_wav), "-af", chain, "-acodec", "pcm_s16le", "-ar", "48000", str(toned_wav)]
        )
        if rc != 0:
            return rc
    else:
        toned_wav = cleaned_wav

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if keep_video:
        if start is not None:
            # Re-encode video when trimming from -s to preserve exact A/V sync
            rc = _run_ffmpeg([
                "-i", str(src),
                *trim,
                "-i", str(toned_wav),
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-c:v", "libx264",
                "-crf", "18",
                "-preset", "veryfast",
                "-c:a", "aac",
                "-b:a", "192k",
                "-shortest",
                str(out_path),
            ])
        else:
            rc = _run_ffmpeg([
                *trim,
                "-i", str(src),
                "-i", str(toned_wav),
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-c:v", "copy",
                "-c:a", "aac",
                "-b:a", "192k",
                "-shortest",
                str(out_path),
            ])
    else:
        rc = _run_ffmpeg(["-i", str(toned_wav), "-acodec", "libmp3lame", "-b:a", "192k", str(out_path)])

    if rc == 0:
        print(f"  [{tone}] guardado en: {out_path}")
    return rc


def run_audio(
    input_file: str,
    tone: str = "natural",
    output_path: str | None = None,
    start: str | None = None,
    duration: str | None = None,
    atten_lim: int = 85,
    keep_video: bool = False,
) -> int:
    """Clean voice audio using DeepFilterNet and apply the chosen FFmpeg tone preset."""
    src = Path(input_file).expanduser().resolve()
    if not src.is_file():
        print(f"ERROR: No existe el archivo '{input_file}'", file=sys.stderr)
        return 1

    df_bin = _find_deepfilter()
    if not df_bin:
        print(
            "ERROR: DeepFilterNet no está instalado todavía.\n"
            "Instalalo en segundos con: trilby audio --install-env",
            file=sys.stderr,
        )
        return 1

    trim = _trim_args(start, duration)

    with tempfile.TemporaryDirectory(prefix="trilby-audio-") as tmp_str:
        tmp = Path(tmp_str)
        out_dir = tmp / "df_out"
        out_dir.mkdir()
        raw_wav = tmp / "clip.wav"
        cleaned_wav = out_dir / "clip.wav"

        print("==> 1/3 Extrayendo audio (48 kHz)...")
        rc = _run_ffmpeg([*trim, "-i", str(src), "-vn", "-acodec", "pcm_s16le", "-ar", "48000", str(raw_wav)])
        if rc != 0:
            return rc

        print(f"==> 2/3 Limpiando ruido con DeepFilterNet (-D -a {atten_lim})...")
        res = subprocess.run(
            [str(df_bin), "-D", "-a", str(atten_lim), "-o", str(out_dir), str(raw_wav)],
            check=False,
        )
        if res.returncode != 0:
            return res.returncode

        if tone == "compare":
            print("==> 3/3 Generando los 4 perfiles (raw, natural, warm, radio)...")
            for preset in ("raw", "natural", "warm", "radio"):
                out_file = src.with_name(f"{src.stem}_{preset}.mp3")
                rc = _apply_tone_and_export(
                    cleaned_wav, src, preset, out_file, trim, start, keep_video=False, tmp=tmp
                )
                if rc != 0:
                    return rc
            return 0

        ext = ".mp4" if keep_video else ".mp3"
        out_file = Path(output_path).expanduser().resolve() if output_path else src.with_name(f"{src.stem}_{tone}{ext}")
        print(f"==> 3/3 Aplicando perfil '{tone}'...")
        return _apply_tone_and_export(
            cleaned_wav, src, tone, out_file, trim, start, keep_video=keep_video, tmp=tmp
        )
