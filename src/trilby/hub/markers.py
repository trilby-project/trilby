"""Live cue markers / highlight bookmarks for Trilby Hub → `trilby clip`."""

from __future__ import annotations

import json
import re
import secrets
import shlex
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from trilby.hub.storage import (
    MARKERS_FILE,
    _get_recordings_dir_str,
    _load_json_dict,
    _validate_stream_name,
    atomic_write_private_text,
)

# MediaMTX default filename pattern: %Y-%m-%d_%H-%M-%S.mp4 (local wall clock)
_MEDIAMTX_TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})(?:\.\d+)?$")


def _fmt_offset(seconds: int | None) -> str:
    if seconds is None or seconds < 0:
        return "—"
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def _parse_block_start_epoch(mp4_path: Path) -> float:
    """Derive the recording block's start epoch from MediaMTX filename or file mtime."""
    m = _MEDIAMTX_TS_RE.match(mp4_path.stem)
    if m:
        try:
            dt = datetime.strptime(m.group(1), "%Y-%m-%d_%H-%M-%S")
            return dt.timestamp()
        except ValueError:
            pass
    try:
        return mp4_path.stat().st_mtime
    except OSError:
        return time.time()


def _find_active_recording_block(
    stream_name: str,
    recordings_dir: str | None = None,
    now_ts: float | None = None,
) -> tuple[Path | None, Path | None, int | None]:
    """Return `(active_mp4, previous_mp4, offset_sec)` for `stream_name` if recordings exist."""
    base = Path(recordings_dir or _get_recordings_dir_str()).expanduser()
    stream_dir = base / stream_name
    if not stream_dir.is_dir():
        return None, None, None

    mp4s = [p for p in stream_dir.iterdir() if p.is_file() and p.suffix.lower() == ".mp4"]
    if not mp4s:
        return None, None, None

    # Sort newest first by parsed start time (falling back to mtime)
    mp4s.sort(key=lambda p: (_parse_block_start_epoch(p), p.name), reverse=True)
    active = mp4s[0]
    prev = mp4s[1] if len(mp4s) > 1 else None
    now = time.time() if now_ts is None else now_ts
    start_ts = _parse_block_start_epoch(active)
    offset_sec = max(0, int(round(now - start_ts)))
    return active, prev, offset_sec


def _build_clip_command(file_path: str | None, clip_start: int | None, duration: int) -> str | None:
    if not file_path or clip_start is None:
        return None
    return f"trilby clip {shlex.quote(file_path)} -s {clip_start} -t {duration}"


def _load_markers_list(markers_file: Path | None = None) -> list[dict[str, Any]]:
    target = markers_file or MARKERS_FILE
    data = _load_json_dict(target)
    raw = data.get("markers")
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    return []


def _save_markers_list(markers: list[dict[str, Any]], markers_file: Path | None = None) -> None:
    target = markers_file or MARKERS_FILE
    atomic_write_private_text(target, json.dumps({"markers": markers}, indent=2, ensure_ascii=False))


def get_markers_data(
    stream: str | None = None,
    limit: int = 100,
    markers_file: Path | None = None,
) -> list[dict[str, Any]]:
    """Return saved cue markers (newest first), optionally filtered by stream name."""
    items = _load_markers_list(markers_file=markers_file)
    if stream:
        items = [m for m in items if m.get("stream") == stream]
    items.sort(key=lambda m: float(m.get("created_at", 0.0)), reverse=True)
    out: list[dict[str, Any]] = []
    for m in items[: max(1, limit)]:
        offset_sec = m.get("offset_sec")
        clip_start = m.get("clip_start")
        duration = int(m.get("duration", 30))
        file_str = m.get("file")
        out.append(
            {
                "id": str(m.get("id", "")),
                "stream": str(m.get("stream", "")),
                "label": str(m.get("label", "")),
                "created_at": float(m.get("created_at", 0.0)),
                "created_iso": str(m.get("created_iso", "")),
                "file": str(file_str) if file_str else None,
                "prev_file": str(m["prev_file"]) if m.get("prev_file") else None,
                "offset_sec": int(offset_sec) if isinstance(offset_sec, (int, float)) else None,
                "offset_fmt": _fmt_offset(int(offset_sec) if isinstance(offset_sec, (int, float)) else None),
                "pre_roll": int(m.get("pre_roll", 15)),
                "duration": duration,
                "clip_start": int(clip_start) if isinstance(clip_start, (int, float)) else None,
                "clip_cmd": _build_clip_command(
                    str(file_str) if file_str else None,
                    int(clip_start) if isinstance(clip_start, (int, float)) else None,
                    duration,
                ),
            }
        )
    return out


def hub_add_marker(
    stream: str,
    label: str = "",
    pre_roll: int = 15,
    duration: int = 30,
    recordings_dir: str | None = None,
    markers_file: Path | None = None,
    now_ts: float | None = None,
) -> tuple[int, dict[str, Any] | None]:
    """Drop a live cue marker on `stream`, resolving the active fMP4 block & pre-roll offset."""
    try:
        clean_stream = _validate_stream_name(stream)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1, None

    if pre_roll < 0 or pre_roll > 3600:
        print("ERROR: --pre-roll must be between 0 and 3600 seconds.", file=sys.stderr)
        return 1, None
    if duration <= 0 or duration > 3600:
        print("ERROR: --duration must be between 1 and 3600 seconds.", file=sys.stderr)
        return 1, None

    now = time.time() if now_ts is None else now_ts
    clean_label = " ".join((label or "").replace("\r", " ").replace("\n", " ").split())[:120]
    active_mp4, prev_mp4, offset_sec = _find_active_recording_block(
        clean_stream,
        recordings_dir=recordings_dir,
        now_ts=now,
    )
    clip_start = max(0, offset_sec - pre_roll) if offset_sec is not None else None
    crosses_boundary = offset_sec is not None and offset_sec < pre_roll and prev_mp4 is not None

    entry: dict[str, Any] = {
        "id": secrets.token_hex(4),
        "stream": clean_stream,
        "label": clean_label or "Highlight",
        "created_at": now,
        "created_iso": datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
        "file": str(active_mp4) if active_mp4 else None,
        "prev_file": str(prev_mp4) if crosses_boundary else None,
        "offset_sec": offset_sec,
        "pre_roll": int(pre_roll),
        "duration": int(duration),
        "clip_start": clip_start,
    }

    markers = _load_markers_list(markers_file=markers_file)
    markers.append(entry)
    # Keep the latest 500 markers to avoid unbounded file growth
    if len(markers) > 500:
        markers = markers[-500:]
    _save_markers_list(markers, markers_file=markers_file)

    clip_cmd = _build_clip_command(entry["file"], clip_start, int(duration))
    entry["offset_fmt"] = _fmt_offset(offset_sec)
    entry["clip_cmd"] = clip_cmd

    print(f"Marker [{entry['id']}] saved on '{clean_stream}': {entry['label']}")
    if active_mp4 and offset_sec is not None:
        print(f"  Block:  {active_mp4.name} @ {entry['offset_fmt']} (pre-roll -{pre_roll}s -> start {clip_start}s)")
        if crosses_boundary and prev_mp4:
            print(f"  Note:   pre-roll reached block start; previous block is {prev_mp4.name}")
        if clip_cmd:
            print(f"  Clip:   {clip_cmd}")
    else:
        print("  Note:   no active fMP4 recording file found yet; timestamp saved for reference.")
    return 0, entry


def hub_mark(
    stream: str,
    label: str = "",
    pre_roll: int = 15,
    duration: int = 30,
    recordings_dir: str | None = None,
    markers_file: Path | None = None,
) -> int:
    rc, _ = hub_add_marker(
        stream=stream,
        label=label,
        pre_roll=pre_roll,
        duration=duration,
        recordings_dir=recordings_dir,
        markers_file=markers_file,
    )
    return rc


def hub_remove_marker(marker_id: str, markers_file: Path | None = None) -> int:
    clean_id = (marker_id or "").strip()
    if not clean_id:
        print("ERROR: Marker ID is required.", file=sys.stderr)
        return 1
    markers = _load_markers_list(markers_file=markers_file)
    kept = [m for m in markers if str(m.get("id", "")) != clean_id]
    if len(kept) == len(markers):
        print(f"ERROR: Marker '{clean_id}' not found.", file=sys.stderr)
        return 1
    _save_markers_list(kept, markers_file=markers_file)
    print(f"Removed marker '{clean_id}'.")
    return 0


def hub_clear_markers(stream: str | None = None, markers_file: Path | None = None) -> int:
    if stream:
        try:
            clean_stream = _validate_stream_name(stream)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        markers = _load_markers_list(markers_file=markers_file)
        kept = [m for m in markers if m.get("stream") != clean_stream]
        _save_markers_list(kept, markers_file=markers_file)
        print(f"Cleared markers for stream '{clean_stream}'.")
        return 0
    _save_markers_list([], markers_file=markers_file)
    print("Cleared all cue markers.")
    return 0


def hub_markers(
    stream: str | None = None,
    as_json: bool = False,
    markers_file: Path | None = None,
) -> int:
    items = get_markers_data(stream=stream, markers_file=markers_file)
    if as_json:
        print(json.dumps(items, indent=2, ensure_ascii=False))
        return 0
    if not items:
        print("No cue markers saved yet. Drop one with: trilby hub mark cam1 \"Highlight\"")
        return 0
    print(f"Saved Cue Markers ({len(items)}):")
    for m in items:
        print(f"  [{m['id']}] {m['created_iso']}  {m['stream']} @ {m['offset_fmt']}  —  {m['label']}")
        if m["clip_cmd"]:
            print(f"         {m['clip_cmd']}")
    return 0
