"""Tests for `trilby transcribe` subtitle builders and `trilby clip` filters."""

from __future__ import annotations

from pathlib import Path

from trilby.clip import _build_layout_filter, _safe_tag, run_clip
from trilby.transcribe import (
    _chunk_words,
    _escape_ass,
    _escape_ffmpeg_filter_path,
    _fmt_ass_time,
    _fmt_srt_time,
    build_ass,
    build_srt,
)


SAMPLE_SEGMENTS = [
    {
        "start": 1.0,
        "end": 3.5,
        "text": "Hola mundo en Trilby.",
        "words": [
            {"start": 1.0, "end": 1.5, "word": "Hola"},
            {"start": 1.5, "end": 2.0, "word": "mundo"},
            {"start": 2.0, "end": 2.5, "word": "en"},
            {"start": 2.5, "end": 3.5, "word": "Trilby."},
        ],
    }
]


def test_time_formatters() -> None:
    assert _fmt_srt_time(0.0) == "00:00:00,000"
    assert _fmt_srt_time(3661.25) == "01:01:01,250"
    assert _fmt_srt_time(-5.0) == "00:00:00,000"

    assert _fmt_ass_time(0.0) == "0:00:00.00"
    assert _fmt_ass_time(65.43) == "0:01:05.43"
    assert _fmt_ass_time(-1.0) == "0:00:00.00"


def test_escape_helpers() -> None:
    assert _escape_ass("{tag}\\text") == r"\{tag\}\text"
    assert _escape_ass("line1\r\nline2") == "line1  line2"
    escaped = _escape_ffmpeg_filter_path(Path("/tmp/a:b'c.ass"))
    assert r"\:" in escaped
    assert r"\'" in escaped


def test_chunk_words_and_subtitle_builders() -> None:
    words = SAMPLE_SEGMENTS[0]["words"]
    chunks = _chunk_words(words, max_words=2)
    assert len(chunks) == 2
    assert [w["word"] for w in chunks[0]] == ["Hola", "mundo"]
    assert [w["word"] for w in chunks[1]] == ["en", "Trilby."]

    srt = build_srt(SAMPLE_SEGMENTS)
    assert "00:00:01,000 --> 00:00:03,500" in srt
    assert "Hola mundo en Trilby." in srt

    ass_horizontal = build_ass(SAMPLE_SEGMENTS, max_words=5)
    assert "PlayResX: 1920" in ass_horizontal
    assert "PlayResY: 1080" in ass_horizontal
    assert r"{\c&H0033E5FF&}Hola" in ass_horizontal

    ass_vertical = build_ass(
        SAMPLE_SEGMENTS,
        max_words=3,
        play_res=(1080, 1920),
        font_size=76,
        margin_v=340,
    )
    assert "PlayResX: 1080" in ass_vertical
    assert "PlayResY: 1920" in ass_vertical
    assert ",76," in ass_vertical
    assert ",340,1" in ass_vertical


def test_clip_layout_filters_and_safe_tag() -> None:
    flag_crop, expr_crop = _build_layout_filter("crop")
    assert flag_crop == "-vf"
    assert "scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos" in expr_crop
    assert "crop=1080:1920,cas=strength=0.35,setsar=1" in expr_crop
    assert "ass=" not in expr_crop

    _, expr_crop_nosharp = _build_layout_filter("crop", sharpen=0.0)
    assert "cas=" not in expr_crop_nosharp

    flag_blur, expr_blur = _build_layout_filter("blur", Path("/tmp/subs.ass"))
    assert flag_blur == "-filter_complex"
    assert "scale=270:480" in expr_blur
    assert "gblur=sigma=7" in expr_blur
    assert "flags=lanczos" in expr_blur
    assert "cas=" not in expr_blur
    assert "overlay=(W-w)/2:(H-h)/2" in expr_blur
    assert "ass=/tmp/subs.ass[vout]" in expr_blur

    _, expr_blur_sharp = _build_layout_filter("blur", sharpen=0.5)
    assert "cas=strength=0.50" in expr_blur_sharp

    assert _safe_tag(None) == "0"
    assert _safe_tag("01:02.5") == "01-02_5"


def test_clip_missing_file_returns_error() -> None:
    assert run_clip("/nonexistent/trilby-missing-video.mp4") == 1
