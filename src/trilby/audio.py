"""Local voice cleanup & studio restoration for Trilby.

Modes:
  - fast:    DeepFilterNet (Rust binary, MIT/Apache-2.0) — fast CPU background noise removal.
  - studio:  resemble-enhance (PyTorch, MIT) — neural speech restoration + dereverberation.
  - compare: runs original + fast + studio on the same clip for direct A/B listening.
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
STUDIO_ENV_DIR = TRILBY_DATA_DIR / "envs" / "audio-studio"
STUDIO_MODEL_DIR = TRILBY_DATA_DIR / "models" / "resemble-enhance"

DEEPFILTER_RELEASE_URL = (
    "https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/"
    "deep-filter-0.5.6-x86_64-unknown-linux-musl"
)

RADIO_CHAIN = (
    "highpass=f=70,"
    "equalizer=f=120:t=q:w=0.9:g=7.0,"
    "equalizer=f=220:t=q:w=1.1:g=2.5,"
    "equalizer=f=4500:t=q:w=0.8:g=-3.0,"
    "acompressor=threshold=-18dB:ratio=4:attack=8:release=140:makeup=3dB,"
    "alimiter=limit=-1.5dB,"
    "loudnorm=I=-16:TP=-1.5:LRA=9"
)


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


def _studio_python() -> Path:
    return STUDIO_ENV_DIR / "bin" / "python"


def _studio_bin() -> Path:
    return STUDIO_ENV_DIR / "bin" / "resemble-enhance"


def _studio_stage2_dir() -> Path:
    return STUDIO_MODEL_DIR / "enhancer_stage2"


def install_audio_env(target: str) -> int:
    """Install isolated audio motor(s): 'fast' (DeepFilterNet), 'studio' (resemble-enhance), or 'all'."""
    targets = ["fast", "studio"] if target == "all" else [target]

    for item in targets:
        if item == "fast":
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

        elif item == "studio":
            uv_bin = shutil.which("uv")
            if not uv_bin:
                print(
                    "ERROR: 'uv' no está instalado. Instalalo primero (ej: sudo dnf install uv).",
                    file=sys.stderr,
                )
                return 1

            STUDIO_ENV_DIR.parent.mkdir(parents=True, exist_ok=True)
            print(f"==> Creando entorno aislado en {STUDIO_ENV_DIR} (Python 3.11)...")
            res_venv = subprocess.run(
                [uv_bin, "venv", "--python", "3.11", str(STUDIO_ENV_DIR)],
                check=False,
            )
            if res_venv.returncode != 0:
                return res_venv.returncode

            print("==> Instalando resemble-enhance y huggingface_hub...")
            res_pip = subprocess.run(
                [
                    uv_bin,
                    "pip",
                    "install",
                    "--python",
                    str(_studio_python()),
                    "resemble-enhance",
                    "huggingface_hub",
                ],
                check=False,
            )
            if res_pip.returncode != 0:
                return res_pip.returncode

            STUDIO_MODEL_DIR.mkdir(parents=True, exist_ok=True)
            print("==> Descargando pesos del modelo ResembleAI/resemble-enhance...")
            dl_code = (
                "from huggingface_hub import snapshot_download; "
                f"snapshot_download(repo_id='ResembleAI/resemble-enhance', "
                f"local_dir={str(STUDIO_MODEL_DIR)!r})"
            )
            res_dl = subprocess.run(
                [str(_studio_python()), "-c", dl_code],
                check=False,
            )
            if res_dl.returncode != 0:
                return res_dl.returncode
            print(f"¡Listo! resemble-enhance listo en: {STUDIO_ENV_DIR}")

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


def _detect_torch_device() -> str:
    py = _studio_python()
    if not py.is_file():
        return "cpu"
    res = subprocess.run(
        [str(py), "-c", "import torch; print('cuda' if torch.cuda.is_available() else 'cpu')"],
        capture_output=True,
        text=True,
        check=False,
    )
    out = res.stdout.strip()
    return out if out in {"cuda", "cpu"} else "cpu"


def _process_single_mode(
    src: Path,
    mode: str,
    out_path: Path,
    start: str | None,
    duration: str | None,
    nfe: int,
    keep_video: bool,
    apply_radio: bool,
) -> int:
    trim = _trim_args(start, duration)

    with tempfile.TemporaryDirectory(prefix="trilby-audio-") as tmp_str:
        tmp = Path(tmp_str)
        in_dir = tmp / "in"
        out_dir = tmp / "out"
        in_dir.mkdir()
        out_dir.mkdir()

        raw_wav = in_dir / "clip.wav"
        enhanced_wav = out_dir / "clip.wav"
        final_wav = tmp / "final.wav"

        if mode == "fast":
            df_bin = _find_deepfilter()
            if not df_bin:
                print(
                    "ERROR: Motor 'fast' (DeepFilterNet) no está instalado.\n"
                    "Instalálo con: trilby audio --install-env fast",
                    file=sys.stderr,
                )
                return 1
            print("==> [fast / DeepFilterNet] 1/3 Extrayendo audio (48 kHz)...")
            rc = _run_ffmpeg([*trim, "-i", str(src), "-vn", "-acodec", "pcm_s16le", "-ar", "48000", str(raw_wav)])
            if rc != 0:
                return rc

            print("==> [fast / DeepFilterNet] 2/3 Limpiando ruido (-D -a 85)...")
            res = subprocess.run(
                [str(df_bin), "-D", "-a", "85", "-o", str(out_dir), str(raw_wav)],
                check=False,
            )
            if res.returncode != 0:
                return res.returncode

        elif mode == "studio":
            resemble_bin = _studio_bin()
            stage2_dir = _studio_stage2_dir()
            if not resemble_bin.is_file() or not stage2_dir.is_dir():
                print(
                    "ERROR: Motor 'studio' (resemble-enhance) no está instalado.\n"
                    "Instalálo con: trilby audio --install-env studio",
                    file=sys.stderr,
                )
                return 1

            device = _detect_torch_device()
            print("==> [studio / resemble-enhance] 1/3 Extrayendo audio (44.1 kHz mono)...")
            rc = _run_ffmpeg(
                [*trim, "-i", str(src), "-vn", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "1", str(raw_wav)]
            )
            if rc != 0:
                return rc

            print(f"==> [studio / resemble-enhance] 2/3 Restaurando voz (device={device}, nfe={nfe})...")
            res = subprocess.run(
                [
                    str(resemble_bin),
                    str(in_dir),
                    str(out_dir),
                    "--run_dir",
                    str(stage2_dir),
                    "--device",
                    device,
                    "--nfe",
                    str(nfe),
                    "--tau",
                    "0.5",
                    "--lambd",
                    "1.0",
                ],
                check=False,
            )
            if res.returncode != 0:
                return res.returncode
        else:
            print(f"ERROR: Modo desconocido '{mode}'", file=sys.stderr)
            return 1

        if apply_radio:
            print(f"==> [{mode}] 3/3 Aplicando cadena cálida de estudio (-16 LUFS)...")
            rc = _run_ffmpeg(
                ["-i", str(enhanced_wav), "-af", RADIO_CHAIN, "-acodec", "pcm_s16le", "-ar", "48000", str(final_wav)]
            )
            if rc != 0:
                return rc
        else:
            print(f"==> [{mode}] 3/3 Exportando salida cruda del motor (--no-radio)...")
            rc = _run_ffmpeg(["-i", str(enhanced_wav), "-acodec", "pcm_s16le", "-ar", "48000", str(final_wav)])
            if rc != 0:
                return rc

        out_path.parent.mkdir(parents=True, exist_ok=True)
        if keep_video:
            if start is not None:
                # Re-encode video when trimming from -s to preserve exact A/V sync
                rc = _run_ffmpeg([
                    "-i", str(src),
                    *trim,
                    "-i", str(final_wav),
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
                    "-i", str(final_wav),
                    "-map", "0:v:0",
                    "-map", "1:a:0",
                    "-c:v", "copy",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-shortest",
                    str(out_path),
                ])
        else:
            rc = _run_ffmpeg(["-i", str(final_wav), "-acodec", "libmp3lame", "-b:a", "192k", str(out_path)])

        if rc == 0:
            print(f"Archivo generado en: {out_path}")
        return rc


def run_audio(
    input_file: str,
    mode: str = "fast",
    output_path: str | None = None,
    start: str | None = None,
    duration: str | None = None,
    nfe: int = 16,
    keep_video: bool = False,
    apply_radio: bool = True,
) -> int:
    """Clean/restore voice audio with 'fast' (DeepFilterNet), 'studio' (resemble-enhance), or 'compare'."""
    src = Path(input_file).expanduser().resolve()
    if not src.is_file():
        print(f"ERROR: No existe el archivo '{input_file}'", file=sys.stderr)
        return 1

    if mode == "compare":
        if keep_video:
            print(
                "NOTA: En modo 'compare' se generan archivos .mp3 para comparación rápida A/B.",
                file=sys.stderr,
            )
        trim = _trim_args(start, duration)
        orig_out = src.with_name(f"{src.stem}_original.mp3")
        fast_out = src.with_name(f"{src.stem}_fast.mp3")
        studio_out = src.with_name(f"{src.stem}_studio.mp3")

        print("==> [compare] Extrayendo referencia original sin procesar...")
        rc = _run_ffmpeg([*trim, "-i", str(src), "-vn", "-acodec", "libmp3lame", "-b:a", "192k", str(orig_out)])
        if rc != 0:
            return rc
        print(f"Referencia original guardada en: {orig_out}")

        rc_fast = _process_single_mode(
            src, "fast", fast_out, start, duration, nfe, keep_video=False, apply_radio=apply_radio
        )
        rc_studio = _process_single_mode(
            src, "studio", studio_out, start, duration, nfe, keep_video=False, apply_radio=apply_radio
        )
        return 0 if (rc_fast == 0 and rc_studio == 0) else 1

    ext = ".mp4" if keep_video else ".mp3"
    if output_path:
        out = Path(output_path).expanduser().resolve()
    else:
        out = src.with_name(f"{src.stem}_{mode}{ext}")

    return _process_single_mode(
        src, mode, out, start, duration, nfe, keep_video=keep_video, apply_radio=apply_radio
    )
