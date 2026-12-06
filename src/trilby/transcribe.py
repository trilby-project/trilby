"""Local speech transcription with word-level timestamps via faster-whisper."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

TRILBY_DATA_DIR = Path(
    os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
) / "trilby"
TRANSCRIBE_ENV_DIR = TRILBY_DATA_DIR / "envs" / "transcribe"


def _env_python() -> Path:
    return TRANSCRIBE_ENV_DIR / "bin" / "python"


def _fmt_srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def install_transcribe_env(python_version: str = "3.12") -> int:
    """Create an isolated uv environment with faster-whisper and PyAV < 17."""
    uv_bin = shutil.which("uv")
    if not uv_bin:
        print(
            "ERROR: 'uv' no está instalado. Instalalo primero (ej: sudo dnf install uv o https://astral.sh/uv).",
            file=sys.stderr,
        )
        return 1

    TRANSCRIBE_ENV_DIR.parent.mkdir(parents=True, exist_ok=True)
    print(f"==> Creando entorno aislado en {TRANSCRIBE_ENV_DIR} (Python {python_version})...")
    res_venv = subprocess.run(
        [uv_bin, "venv", "--python", python_version, str(TRANSCRIBE_ENV_DIR)],
        check=False,
    )
    if res_venv.returncode != 0:
        return res_venv.returncode

    print("==> Instalando faster-whisper y av<17...")
    res_pip = subprocess.run(
        [
            uv_bin,
            "pip",
            "install",
            "--python",
            str(_env_python()),
            "faster-whisper",
            "av<17",
        ],
        check=False,
    )
    if res_pip.returncode == 0:
        print("¡Listo! Ya podés usar: trilby transcribe <archivo>")
    return res_pip.returncode


def _run_in_process(
    input_path: Path,
    lang: str,
    model_name: str,
    compute_type: str,
    device: str,
    srt_out: Path | None,
    json_out: Path | None,
) -> int:
    from faster_whisper import WhisperModel  # type: ignore[import-not-found]

    model = WhisperModel(model_name, device=device, compute_type=compute_type)
    segments, _info = model.transcribe(
        str(input_path),
        language=lang,
        word_timestamps=True,
        vad_filter=True,
    )

    srt_lines: list[str] = []
    json_segments: list[dict[str, object]] = []

    for idx, seg in enumerate(segments, start=1):
        text = seg.text.strip()
        print(f"[{seg.start:7.2f}s -> {seg.end:7.2f}s] {text}")
        srt_lines.append(
            f"{idx}\n{_fmt_srt_time(seg.start)} --> {_fmt_srt_time(seg.end)}\n{text}\n"
        )
        json_segments.append(
            {
                "start": round(seg.start, 3),
                "end": round(seg.end, 3),
                "text": text,
                "words": [
                    {
                        "start": round(w.start, 3),
                        "end": round(w.end, 3),
                        "word": w.word,
                    }
                    for w in (seg.words or [])
                ],
            }
        )

    if srt_out is not None:
        srt_out.parent.mkdir(parents=True, exist_ok=True)
        srt_out.write_text("\n".join(srt_lines), encoding="utf-8")
        print(f"SRT guardado en: {srt_out}")

    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(
            json.dumps(json_segments, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"JSON guardado en: {json_out}")

    return 0


def run_transcribe(
    input_file: str,
    lang: str = "es",
    model: str = "small",
    compute_type: str = "int8",
    device: str = "cpu",
    srt_path: str | None = None,
    json_path: str | None = None,
) -> int:
    """Transcribe an audio/video file, delegating to Trilby's isolated uv venv if needed."""
    src = Path(input_file).expanduser().resolve()
    if not src.is_file():
        print(f"ERROR: No existe el archivo '{input_file}'", file=sys.stderr)
        return 1

    srt_out = Path(srt_path).expanduser().resolve() if srt_path else None
    json_out = Path(json_path).expanduser().resolve() if json_path else None

    # 1. If faster_whisper is available in the current interpreter, run directly.
    try:
        __import__("faster_whisper")
        return _run_in_process(src, lang, model, compute_type, device, srt_out, json_out)
    except ImportError:
        pass

    # 2. Otherwise delegate to Trilby's managed isolated uv environment.
    managed_py = _env_python()
    if managed_py.is_file() and Path(sys.executable).resolve() != managed_py.resolve():
        cmd = [
            str(managed_py),
            "-m",
            "trilby",
            "transcribe",
            str(src),
            "--lang",
            lang,
            "--model",
            model,
            "--compute-type",
            compute_type,
            "--device",
            device,
        ]
        if srt_out is not None:
            cmd.extend(["--srt", str(srt_out)])
        if json_out is not None:
            cmd.extend(["--json", str(json_out)])

        env = os.environ.copy()
        pkg_root = str(Path(__file__).resolve().parents[1])
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{pkg_root}:{existing_pp}" if existing_pp else pkg_root

        res = subprocess.run(cmd, env=env, check=False)
        return res.returncode

    print(
        "ERROR: 'faster-whisper' no está instalado todavía.\n"
        "Creá el entorno aislado de Trilby con:\n"
        "  trilby transcribe --install-env",
        file=sys.stderr,
    )
    return 1
