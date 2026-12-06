"""Local speech transcription & dynamic subtitle generation via faster-whisper."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any

TRILBY_DATA_DIR = Path(
    os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
) / "trilby"
TRANSCRIBE_ENV_DIR = TRILBY_DATA_DIR / "envs" / "transcribe"


def _env_python() -> Path:
    return TRANSCRIBE_ENV_DIR / "bin" / "python"


def _fmt_srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _fmt_ass_time(seconds: float) -> str:
    cs = int(round(max(0.0, seconds) * 100))
    h, rem = divmod(cs, 360_000)
    m, rem = divmod(rem, 6_000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape_ass(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")


def _chunk_words(words: list[dict[str, Any]], max_words: int) -> list[list[dict[str, Any]]]:
    """Group words into short readable chunks respecting punctuation."""
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for w in words:
        token = str(w.get("word", "")).strip()
        if not token:
            continue
        current.append({
            "start": float(w["start"]),
            "end": float(w["end"]),
            "word": token,
        })
        ends_sentence = token[-1] in ".?!;:"
        if len(current) >= max_words or (ends_sentence and len(current) >= 2):
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)
    return chunks


def build_srt(segments: list[dict[str, Any]]) -> str:
    """Build standard static .srt subtitle content from segments."""
    lines: list[str] = []
    for idx, seg in enumerate(segments, start=1):
        start = _fmt_srt_time(float(seg["start"]))
        end = _fmt_srt_time(float(seg["end"]))
        text = str(seg["text"]).strip()
        lines.append(f"{idx}\n{start} --> {end}\n{text}\n")
    return "\n".join(lines)


def build_ass(
    segments: list[dict[str, Any]],
    style: str = "highlight",
    max_words: int = 4,
) -> str:
    """Build animated word-by-word .ass subtitles from word-timestamped segments.

    Styles:
      - highlight: displays a short chunk (max_words) and highlights the active spoken word.
      - build: reveals words progressively one by one as the narrator speaks.
    """
    header = "\n".join([
        "[Script Info]",
        "Title: Trilby Dynamic Subtitles",
        "ScriptType: v4.00+",
        "PlayResX: 1920",
        "PlayResY: 1080",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,DejaVu Sans,64,&H00FFFFFF,&H0000D7FF,&H00121212,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,80,80,75,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ])

    events: list[str] = []
    # ASS colors are BGR: &H0033E5FF& = bright warm yellow (#FFE533), &H00FFFFFF& = white
    active_color = r"{\c&H0033E5FF&}"
    normal_color = r"{\c&H00FFFFFF&}"

    for seg in segments:
        words = seg.get("words") or []
        if not words:
            start = _fmt_ass_time(float(seg["start"]))
            end = _fmt_ass_time(float(seg["end"]))
            txt = _escape_ass(str(seg["text"]).strip())
            events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{txt}")
            continue

        for chunk in _chunk_words(words, max(1, max_words)):
            for i, word_item in enumerate(chunk):
                w_start = word_item["start"]
                # Extend smoothly to the next word's start inside the same chunk to avoid flicker
                if i + 1 < len(chunk):
                    w_end = max(word_item["end"], chunk[i + 1]["start"])
                else:
                    w_end = max(word_item["end"], w_start + 0.12)

                if style == "build":
                    visible = chunk[: i + 1]
                    parts = [
                        f"{active_color}{_escape_ass(w['word'])}{normal_color}"
                        if idx == i
                        else _escape_ass(w["word"])
                        for idx, w in enumerate(visible)
                    ]
                else:  # highlight
                    parts = [
                        f"{active_color}{_escape_ass(w['word'])}{normal_color}"
                        if idx == i
                        else _escape_ass(w["word"])
                        for idx, w in enumerate(chunk)
                    ]

                line_text = " ".join(parts)
                events.append(
                    f"Dialogue: 0,{_fmt_ass_time(w_start)},{_fmt_ass_time(w_end)},Default,,0,0,0,,{line_text}"
                )

    return header + "\n" + "\n".join(events) + "\n"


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


def _write_outputs(
    segments: list[dict[str, Any]],
    srt_out: Path | None,
    json_out: Path | None,
    ass_out: Path | None,
    ass_style: str,
    max_words: int,
) -> None:
    if srt_out is not None:
        srt_out.parent.mkdir(parents=True, exist_ok=True)
        srt_out.write_text(build_srt(segments), encoding="utf-8")
        print(f"SRT guardado en: {srt_out}")

    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(
            json.dumps(segments, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"JSON guardado en: {json_out}")

    if ass_out is not None:
        ass_out.parent.mkdir(parents=True, exist_ok=True)
        ass_out.write_text(
            build_ass(segments, style=ass_style, max_words=max_words),
            encoding="utf-8",
        )
        print(f"ASS ({ass_style}, max {max_words} palabras) guardado en: {ass_out}")


def _run_in_process(
    input_path: Path,
    lang: str,
    model_name: str,
    compute_type: str,
    device: str,
    srt_out: Path | None,
    json_out: Path | None,
    ass_out: Path | None,
    ass_style: str,
    max_words: int,
) -> int:
    from faster_whisper import WhisperModel  # type: ignore[import-not-found]

    model = WhisperModel(model_name, device=device, compute_type=compute_type)
    segments_iter, _info = model.transcribe(
        str(input_path),
        language=lang,
        word_timestamps=True,
        vad_filter=True,
    )

    json_segments: list[dict[str, Any]] = []
    for seg in segments_iter:
        text = seg.text.strip()
        print(f"[{seg.start:7.2f}s -> {seg.end:7.2f}s] {text}")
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

    _write_outputs(json_segments, srt_out, json_out, ass_out, ass_style, max_words)
    return 0


def run_transcribe(
    input_file: str,
    lang: str = "es",
    model: str = "small",
    compute_type: str = "int8",
    device: str = "cpu",
    srt_path: str | None = None,
    json_path: str | None = None,
    ass_path: str | None = None,
    ass_style: str = "highlight",
    max_words: int = 4,
) -> int:
    """Transcribe audio/video (or convert an existing Trilby .json) to SRT/JSON/ASS."""
    src = Path(input_file).expanduser().resolve()
    if not src.is_file():
        print(f"ERROR: No existe el archivo '{input_file}'", file=sys.stderr)
        return 1

    srt_out = Path(srt_path).expanduser().resolve() if srt_path else None
    json_out = Path(json_path).expanduser().resolve() if json_path else None
    ass_out = Path(ass_path).expanduser().resolve() if ass_path else None

    # Fast path: reuse an existing word-timestamped JSON without re-running Whisper
    if src.suffix.lower() == ".json":
        segments = json.loads(src.read_text(encoding="utf-8"))
        if not isinstance(segments, list):
            print("ERROR: El JSON de entrada no tiene formato de lista de segmentos.", file=sys.stderr)
            return 1
        _write_outputs(segments, srt_out, json_out, ass_out, ass_style, max_words)
        return 0

    # 1. If faster_whisper is available in the current interpreter, run directly.
    try:
        __import__("faster_whisper")
        return _run_in_process(
            src, lang, model, compute_type, device, srt_out, json_out, ass_out, ass_style, max_words
        )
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
            "--ass-style",
            ass_style,
            "--max-words",
            str(max_words),
        ]
        if srt_out is not None:
            cmd.extend(["--srt", str(srt_out)])
        if json_out is not None:
            cmd.extend(["--json", str(json_out)])
        if ass_out is not None:
            cmd.extend(["--ass", str(ass_out)])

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
