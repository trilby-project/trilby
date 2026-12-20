"""Local speech transcription & dynamic subtitle generation via faster-whisper."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from trilby.encoders import select_h264_video_args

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
    cleaned = text.replace("\r", " ").replace("\n", " ")
    return cleaned.replace("{", r"\{").replace("}", r"\}")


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
    max_words: int = 5,
    play_res: tuple[int, int] = (1920, 1080),
    font_size: int = 64,
    margin_v: int = 75,
) -> str:
    """Build animated word-highlight .ass subtitles from word-timestamped segments."""
    res_x, res_y = play_res
    header = "\n".join([
        "[Script Info]",
        "Title: Trilby Dynamic Subtitles",
        "ScriptType: v4.00+",
        f"PlayResX: {res_x}",
        f"PlayResY: {res_y}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,DejaVu Sans,{font_size},&H00FFFFFF,&H0000D7FF,&H00121212,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,60,60,{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ])

    events: list[str] = []
    # ASS colors are BGR: &H0033E5FF& = bright warm yellow (#FFE533), &H00FFFFFF& = white
    active_color = r"{\c&H0033E5FF&}"
    normal_color = r"{\c&H00FFFFFF&}"

    # Collect all chunks across segments first so we can clamp boundaries cleanly
    all_chunks: list[list[dict[str, Any]]] = []
    for seg in segments:
        words = seg.get("words") or []
        if not words:
            start = _fmt_ass_time(float(seg["start"]))
            end = _fmt_ass_time(float(seg["end"]))
            txt = _escape_ass(str(seg["text"]).strip())
            events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{txt}")
            continue
        all_chunks.extend(_chunk_words(words, max(1, max_words)))

    for c_idx, chunk in enumerate(all_chunks):
        next_chunk_start = (
            all_chunks[c_idx + 1][0]["start"] if c_idx + 1 < len(all_chunks) else None
        )
        for i, word_item in enumerate(chunk):
            w_start = float(word_item["start"])
            raw_end = max(float(word_item["end"]), w_start + 0.08)
            if i + 1 < len(chunk):
                next_w_start = float(chunk[i + 1]["start"])
                if next_w_start <= w_start:
                    next_w_start = w_start + 0.05
                # Bridge short gaps (<= 0.6s) smoothly; never overlap next_w_start
                if 0.0 <= (next_w_start - raw_end) <= 0.6:
                    w_end = next_w_start
                else:
                    w_end = min(raw_end, next_w_start)
            else:
                w_end = max(float(word_item["end"]), w_start + 0.12)
                if next_chunk_start is not None and next_chunk_start > w_start:
                    w_end = min(w_end, next_chunk_start)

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
            "ERROR: 'uv' is not installed. Install it first (e.g. sudo dnf install uv or https://astral.sh/uv).",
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
            build_ass(segments, max_words=max_words),
            encoding="utf-8",
        )
        print(f"ASS guardado en: {ass_out} (max {max_words} palabras)")


def _run_in_process(
    input_path: Path,
    lang: str,
    model_name: str,
    compute_type: str,
    device: str,
    srt_out: Path | None,
    json_out: Path | None,
    ass_out: Path | None,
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

    _write_outputs(json_segments, srt_out, json_out, ass_out, max_words)
    return 0


_WHISPER_WORKER_CODE = """
import json, sys
from faster_whisper import WhisperModel

src, lang, model_name, compute_type, device, out_json = sys.argv[1:7]
model = WhisperModel(model_name, device=device, compute_type=compute_type)
segments_iter, _ = model.transcribe(src, language=lang, word_timestamps=True, vad_filter=True)
out = []
for seg in segments_iter:
    text = seg.text.strip()
    print(f"[{seg.start:7.2f}s -> {seg.end:7.2f}s] {text}", flush=True)
    out.append({
        "start": round(seg.start, 3),
        "end": round(seg.end, 3),
        "text": text,
        "words": [
            {"start": round(w.start, 3), "end": round(w.end, 3), "word": w.word}
            for w in (seg.words or [])
        ],
    })
with open(out_json, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
"""


def _escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape a filesystem path for unquoted FFmpeg libavfilter `ass=filename=...` option."""
    s = str(path)
    for ch in ("\\", "'", ":", "[", "]", ",", ";"):
        s = s.replace(ch, "\\" + ch)
    return s


def burn_ass_to_video(video_path: Path, ass_path: Path, output_video: Path) -> int:
    """Burn an .ass subtitle file permanently into a new MP4 video via FFmpeg."""
    if output_video.resolve() == video_path.resolve():
        print("ERROR: Output video path cannot overwrite the input video.", file=sys.stderr)
        return 1

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        print("ERROR: 'ffmpeg' is not installed.", file=sys.stderr)
        return 1

    output_video.parent.mkdir(parents=True, exist_ok=True)
    video_args = select_h264_video_args(ffmpeg_bin)
    print(f"==> Burning .ass subtitles into: {output_video} ...")

    # Stage .ass as 'subs.ass' inside a clean temp working directory so paths with
    # apostrophes, brackets, colons, or spaces never break libavfilter parsing.
    with tempfile.TemporaryDirectory(prefix="trilby-ass-") as tmp_str:
        tmp_dir = Path(tmp_str)
        staged_ass = tmp_dir / "subs.ass"
        shutil.copyfile(ass_path, staged_ass)
        res = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "warning",
                "-stats",
                "-i",
                str(video_path.resolve()),
                "-vf",
                "ass=subs.ass",
                *video_args,
                "-c:a",
                "copy",
                str(output_video.resolve()),
            ],
            cwd=str(tmp_dir),
            capture_output=True,
            text=True,
            check=False,
        )
    if res.returncode != 0 and res.stderr:
        print(res.stderr.strip(), file=sys.stderr)
    if res.returncode == 0:
        print(f"Subtitled video saved to: {output_video}")
    return res.returncode


def run_transcribe(
    input_file: str,
    lang: str = "es",
    model: str = "small",
    compute_type: str = "int8",
    device: str = "cpu",
    srt_path: str | None = None,
    json_path: str | None = None,
    ass_path: str | None = None,
    max_words: int = 5,
    burn: str | None = None,
) -> int:
    """Transcribe audio/video (or convert an existing Trilby .json) to SRT/JSON/ASS, optionally burning .ass."""
    src = Path(input_file).expanduser().resolve()
    if not src.is_file():
        print(f"ERROR: File not found: '{input_file}'", file=sys.stderr)
        return 1

    if burn is not None and src.suffix.lower() == ".json":
        print(
            "ERROR: '--burn' requiere un archivo de video como entrada, no un .json.",
            file=sys.stderr,
        )
        return 1

    srt_out = Path(srt_path).expanduser().resolve() if srt_path else None
    json_out = Path(json_path).expanduser().resolve() if json_path else None
    ass_out = Path(ass_path).expanduser().resolve() if ass_path else None

    # If no explicit output flags were given, auto-generate .ass (and .json for media) alongside input
    if srt_out is None and json_out is None and ass_out is None:
        ass_out = src.with_suffix(".ass")
        if src.suffix.lower() != ".json":
            json_out = src.with_suffix(".json")
    elif burn is not None and ass_out is None:
        # --burn always needs an .ass file alongside the video
        ass_out = src.with_suffix(".ass")

    burn_out: Path | None = None
    if burn is not None:
        if burn == "__AUTO__":
            burn_out = src.with_name(f"{src.stem}_subs.mp4")
        else:
            burn_out = Path(burn).expanduser().resolve()
        if burn_out == src:
            print("ERROR: '--burn' output path cannot overwrite the input video.", file=sys.stderr)
            return 1

    # Fast path: reuse an existing word-timestamped JSON without re-running Whisper
    if src.suffix.lower() == ".json":
        try:
            segments = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: Invalid JSON file '{src}': {exc}", file=sys.stderr)
            return 1
        if not isinstance(segments, list) or not all(
            isinstance(s, dict) and "start" in s and "end" in s and "text" in s for s in segments
        ):
            print("ERROR: Input JSON is not a valid list of Trilby segments.", file=sys.stderr)
            return 1
        _write_outputs(segments, srt_out, json_out, ass_out, max_words)
        return 0

    # 1. If faster_whisper is available in the current interpreter, run directly.
    try:
        __import__("faster_whisper")
        rc = _run_in_process(
            src, lang, model, compute_type, device, srt_out, json_out, ass_out, max_words
        )
        if rc == 0 and burn_out is not None and ass_out is not None:
            return burn_ass_to_video(src, ass_out, burn_out)
        return rc
    except ImportError:
        pass

    # 2. Otherwise delegate ONLY Whisper inference to Trilby's isolated uv venv
    #    (checking sys.prefix, never injecting host site-packages into PYTHONPATH).
    managed_py = _env_python()
    if managed_py.is_file() and Path(sys.prefix).resolve() != TRANSCRIBE_ENV_DIR.resolve():
        with tempfile.TemporaryDirectory(prefix="trilby-whisper-") as tmp_str:
            tmp_json = Path(tmp_str) / "segments.json"
            res = subprocess.run(
                [
                    str(managed_py),
                    "-c",
                    _WHISPER_WORKER_CODE,
                    str(src),
                    lang,
                    model,
                    compute_type,
                    device,
                    str(tmp_json),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.stdout:
                print(res.stdout.rstrip())
            if res.returncode != 0:
                if res.stderr:
                    print(res.stderr.strip(), file=sys.stderr)
                return res.returncode
            try:
                segments = json.loads(tmp_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                print(f"ERROR reading Whisper segments: {exc}", file=sys.stderr)
                return 1

        _write_outputs(segments, srt_out, json_out, ass_out, max_words)
        if burn_out is not None and ass_out is not None:
            return burn_ass_to_video(src, ass_out, burn_out)
        return 0

    print(
        "ERROR: 'faster-whisper' is not installed yet.\n"
        "Create Trilby's isolated environment with:\n"
        "  trilby transcribe --install-env",
        file=sys.stderr,
    )
    return 1
