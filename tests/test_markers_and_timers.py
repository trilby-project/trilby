"""Tests for Trilby Hub live cue markers (`trilby hub mark/markers`) and live timers."""

from __future__ import annotations

import http.client
import json
import threading
from datetime import datetime
from pathlib import Path

import pytest

from trilby.hub import (
    create_hub_http_server,
    get_markers_data,
    hub_add_marker,
    hub_clear_markers,
    hub_remove_marker,
)
from trilby.hub.markers import _fmt_offset
from trilby.hub.streams import _parse_iso_epoch


def test_fmt_offset_and_iso_epoch() -> None:
    assert _fmt_offset(None) == "—"
    assert _fmt_offset(0) == "00:00"
    assert _fmt_offset(70) == "01:10"
    assert _fmt_offset(3661) == "01:01:01"

    ts_z = _parse_iso_epoch("2026-12-21T19:00:00Z")
    ts_off = _parse_iso_epoch("2026-12-21T16:00:00-03:00")
    assert ts_z is not None and ts_off is not None
    assert abs(ts_z - ts_off) < 1e-3
    assert _parse_iso_epoch("") is None
    assert _parse_iso_epoch("not-a-date") is None


def test_cue_marker_resolves_active_fmp4_and_preroll(tmp_path: Path) -> None:
    rec_dir = tmp_path / "rec"
    cam_dir = rec_dir / "cam1"
    cam_dir.mkdir(parents=True)
    markers_file = tmp_path / "markers.json"

    block_dt = datetime(2026, 12, 21, 16, 0, 0)
    active_mp4 = cam_dir / "2026-12-21_16-00-00.mp4"
    active_mp4.write_bytes(b"fmp4")

    # Mark at 01:10 (70s) into the block with 10s pre-roll and 30s duration
    now_ts = block_dt.timestamp() + 70
    rc, entry = hub_add_marker(
        stream="cam1",
        label="Triple en el ultimo segundo",
        pre_roll=10,
        duration=30,
        recordings_dir=str(rec_dir),
        markers_file=markers_file,
        now_ts=now_ts,
    )
    assert rc == 0 and entry is not None
    assert entry["offset_sec"] == 70
    assert entry["offset_fmt"] == "01:10"
    assert entry["clip_start"] == 60
    assert entry["prev_file"] is None
    assert entry["file"] == str(active_mp4)
    assert f"-s 60 -t 30" in str(entry["clip_cmd"])

    loaded = get_markers_data(stream="cam1", markers_file=markers_file)
    assert len(loaded) == 1
    assert loaded[0]["id"] == entry["id"]
    assert loaded[0]["label"] == "Triple en el ultimo segundo"


def test_cue_marker_block_boundary_tracks_previous_file(tmp_path: Path) -> None:
    rec_dir = tmp_path / "rec"
    cam_dir = rec_dir / "cam1"
    cam_dir.mkdir(parents=True)
    markers_file = tmp_path / "markers.json"

    prev_mp4 = cam_dir / "2026-12-21_16-00-00.mp4"
    active_mp4 = cam_dir / "2026-12-21_16-10-00.mp4"
    prev_mp4.write_bytes(b"old")
    active_mp4.write_bytes(b"new")

    # 5 seconds into the new block, with 15s pre-roll -> clamps clip_start=0 and records prev_file
    now_ts = datetime(2026, 12, 21, 16, 10, 5).timestamp()
    rc, entry = hub_add_marker(
        stream="cam1",
        label="Inicio bloque",
        pre_roll=15,
        duration=30,
        recordings_dir=str(rec_dir),
        markers_file=markers_file,
        now_ts=now_ts,
    )
    assert rc == 0 and entry is not None
    assert entry["offset_sec"] == 5
    assert entry["clip_start"] == 0
    assert entry["prev_file"] == str(prev_mp4)


def test_cue_marker_without_recording_and_crud(tmp_path: Path) -> None:
    markers_file = tmp_path / "markers.json"
    rc, e1 = hub_add_marker(
        stream="pgm",
        label="Sin grabacion",
        recordings_dir=str(tmp_path / "empty"),
        markers_file=markers_file,
    )
    assert rc == 0 and e1 is not None
    assert e1["file"] is None
    assert e1["clip_cmd"] is None

    rc, e2 = hub_add_marker(
        stream="cam2",
        label="Otro",
        recordings_dir=str(tmp_path / "empty"),
        markers_file=markers_file,
    )
    assert rc == 0 and e2 is not None
    assert len(get_markers_data(markers_file=markers_file)) == 2

    assert hub_remove_marker(e1["id"], markers_file=markers_file) == 0
    assert len(get_markers_data(markers_file=markers_file)) == 1
    assert hub_remove_marker("nonexistent", markers_file=markers_file) == 1

    assert hub_clear_markers(stream="cam2", markers_file=markers_file) == 0
    assert get_markers_data(markers_file=markers_file) == []


def test_http_ui_markers_endpoints_require_token(tmp_path: Path, monkeypatch) -> None:
    import trilby.hub.markers as markers_mod
    import trilby.hub.storage as storage_mod

    monkeypatch.setattr(markers_mod, "MARKERS_FILE", tmp_path / "markers.json")
    monkeypatch.setattr(storage_mod, "STATE_FILE", tmp_path / "state.json")
    server, token = create_hub_http_server("127.0.0.1", 0, csrf_token="mk-tok")
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        def call(method: str, path: str, body: dict | None = None, with_token: bool = True):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            hdrs = {"Host": f"127.0.0.1:{port}"}
            if with_token:
                hdrs["X-Trilby-Token"] = token
            raw = None
            if body is not None:
                raw = json.dumps(body).encode()
                hdrs["Content-Type"] = "application/json"
            conn.request(method, path, body=raw, headers=hdrs)
            resp = conn.getresponse()
            data = json.loads(resp.read().decode())
            conn.close()
            return resp.status, data

        assert call("GET", "/api/markers", with_token=False)[0] == 403
        st, out = call("POST", "/api/markers/add", {"stream": "cam1", "label": "Gol", "pre_roll": 10, "duration": 25})
        assert st == 200 and out["ok"] is True
        mid = out["marker"]["id"]

        st, items = call("GET", "/api/markers")
        assert st == 200 and len(items) == 1 and items[0]["label"] == "Gol"

        st, out = call("POST", "/api/markers/remove", {"id": mid})
        assert st == 200 and out["ok"] is True
        assert call("GET", "/api/markers")[1] == []

        new_dir = tmp_path / "custom_recordings"
        st, out = call("POST", "/api/recordings-dir", {"path": str(new_dir)})
        assert st == 200 and out["ok"] is True
        assert new_dir.is_dir()

        assert call("GET", f"/api/fs/list?path={tmp_path}", with_token=False)[0] == 403
        st, listing = call("GET", f"/api/fs/list?path={tmp_path}")
        assert st == 200 and listing["path"] == str(tmp_path)
        assert any(d["name"] == "custom_recordings" for d in listing["dirs"])
    finally:
        server.shutdown()
        server.server_close()


def test_marker_output_paths_preserve_crop_blur_and_subs() -> None:
    from trilby.hub.markers import _build_marker_output_path

    ts = "2026-12-21 22:40:15"
    p_crop = _build_marker_output_path("/rec/cam1/a.mp4", "cam1", "abcd1234", "Highlight", "/rec", layout="crop", subs=False, created_iso=ts)
    p_blur = _build_marker_output_path("/rec/cam1/a.mp4", "cam1", "abcd1234", "Highlight", "/rec", layout="blur", subs=False, created_iso=ts)
    p_crop_subs = _build_marker_output_path("/rec/cam1/a.mp4", "cam1", "abcd1234", "triple", "/rec", layout="crop", subs=True, created_iso=ts)
    p_blur_subs = _build_marker_output_path("/rec/cam1/a.mp4", "cam1", "abcd1234", "triple", "/rec", layout="blur", subs=True, clean_audio=True, created_iso=ts)
    assert len({p_crop, p_blur, p_crop_subs, p_blur_subs}) == 4
    assert p_crop.endswith("/cam1_2026-12-21_22-40-15_crop.mp4")
    assert p_blur.endswith("/cam1_2026-12-21_22-40-15_blur.mp4")
    assert p_crop_subs.endswith("/cam1_2026-12-21_22-40-15_triple_crop_subs.mp4")
    assert p_blur_subs.endswith("/cam1_2026-12-21_22-40-15_triple_blur_subs_clean.mp4")


def test_hub_transcribe_marker_passes_burn_none(tmp_path: Path, monkeypatch) -> None:
    import trilby.hub.markers as markers_mod
    import trilby.transcribe as transcribe_mod

    rec_dir = tmp_path / "rec"
    cam_dir = rec_dir / "cam1"
    cam_dir.mkdir(parents=True)
    mp4 = cam_dir / "2026-12-21_19-32-16.mp4"
    mp4.write_bytes(b"fake")
    markers_file = tmp_path / "markers.json"

    rc, entry = hub_add_marker(
        stream="cam1",
        label="Test",
        recordings_dir=str(rec_dir),
        markers_file=markers_file,
        now_ts=datetime(2026, 12, 21, 19, 33, 0).timestamp(),
    )
    assert rc == 0 and entry is not None

    monkeypatch.setattr(markers_mod, "_get_recordings_dir_str", lambda: str(rec_dir))
    monkeypatch.setattr(markers_mod.shutil, "which", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)

    class _FakeProc:
        returncode = 0
        stderr = ""

    monkeypatch.setattr(markers_mod.subprocess, "run", lambda *a, **k: _FakeProc())
    captured: dict = {}

    def fake_run_transcribe(**kwargs):
        captured.update(kwargs)
        assert kwargs.get("burn") is None, "burn must be None, not False"
        return 0

    monkeypatch.setattr(transcribe_mod, "run_transcribe", fake_run_transcribe)
    rc2, srt = markers_mod.hub_transcribe_marker(entry["id"], markers_file=markers_file)
    assert rc2 == 0 and srt is not None and srt.endswith(".srt")
    assert captured["burn"] is None


def test_http_ui_clip_stream_range_and_security(tmp_path: Path, monkeypatch) -> None:
    import trilby.hub.markers as markers_mod

    rec_dir = tmp_path / "rec"
    clips_dir = rec_dir / "clips"
    clips_dir.mkdir(parents=True)
    clip_file = clips_dir / "cam1_gol_abcd1234_crop.mp4"
    clip_file.write_bytes(b"0123456789ABCDEF")

    markers_file = tmp_path / "markers.json"
    markers_file.write_text(
        json.dumps(
            {
                "markers": [
                    {
                        "id": "abcd1234",
                        "stream": "cam1",
                        "label": "Gol",
                        "created_at": 1700000000.0,
                        "created_iso": "2026-12-21 21:00:00",
                        "file": str(rec_dir / "cam1" / "a.mp4"),
                        "offset_sec": 30,
                        "pre_roll": 15,
                        "duration": 30,
                        "clip_start": 15,
                        "rendered_file": str(clip_file),
                        "rendered_files": [str(clip_file)],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(markers_mod, "MARKERS_FILE", markers_file)

    server, token = create_hub_http_server("127.0.0.1", 0, csrf_token="clip-tok")
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        def raw_get(path: str, headers: dict | None = None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            hdrs = {"Host": f"127.0.0.1:{port}"}
            hdrs.update(headers or {})
            conn.request("GET", path, headers=hdrs)
            resp = conn.getresponse()
            body = resp.read()
            rh = dict(resp.getheaders())
            conn.close()
            return resp.status, rh, body

        # Missing token -> 403
        assert raw_get(f"/api/clips/stream?id=abcd1234&file={clip_file.name}")[0] == 403
        # Traversal attempt -> 400
        assert raw_get(f"/api/clips/stream?id=abcd1234&file=../secret.mp4&token={token}")[0] == 400
        # Full stream -> 200
        st, rh, body = raw_get(f"/api/clips/stream?id=abcd1234&file={clip_file.name}&token={token}")
        assert st == 200 and body == b"0123456789ABCDEF" and rh["Content-Type"] == "video/mp4"
        # Byte-range request -> 206 Partial Content
        st, rh, body = raw_get(
            f"/api/clips/stream?id=abcd1234&file={clip_file.name}&token={token}",
            headers={"Range": "bytes=2-5"},
        )
        assert st == 206 and body == b"2345" and rh["Content-Range"] == "bytes 2-5/16"
    finally:
        server.shutdown()
        server.server_close()


def test_relay_supervisor_state_updates(tmp_path: Path) -> None:
    from trilby.hub.relay_supervisor import _update_relay_state
    from trilby.hub.storage import _load_relays, _save_relays

    relays_file = tmp_path / "relays.json"
    _save_relays(
        {"yt": {"stream": "cam1", "url": "rtmp://a.rtmp.youtube.com/live2/xxxx", "pid": 999999}},
        relays_file=relays_file,
    )
    _update_relay_state("yt", relays_file, status="reconnecting", restarts=2, last_error="ffmpeg exited (code 1)")
    saved = _load_relays(relays_file=relays_file)["yt"]
    assert saved["status"] == "reconnecting"
    assert saved["restarts"] == 2
    assert "code 1" in saved["last_error"]




def test_cue_marker_utc_podman_filename_and_unique_outputs(tmp_path: Path) -> None:
    """Podman containers write UTC filenames; markers must compute real offset and unique -o paths."""
    from datetime import timezone

    rec_dir = tmp_path / "rec"
    cam_dir = rec_dir / "cam1"
    cam_dir.mkdir(parents=True)
    markers_file = tmp_path / "markers.json"

    utc_start = datetime(2026, 12, 21, 21, 50, 0, tzinfo=timezone.utc)
    active_mp4 = cam_dir / utc_start.strftime("%Y-%m-%d_%H-%M-%S.mp4")
    active_mp4.write_bytes(b"fmp4")

    # 95 seconds after UTC start -> offset must be 95s (01:35), NOT clamped to 0!
    rc1, m1 = hub_add_marker(
        stream="cam1",
        label="Marca 1",
        pre_roll=15,
        duration=30,
        recordings_dir=str(rec_dir),
        markers_file=markers_file,
        now_ts=utc_start.timestamp() + 95,
    )
    rc2, m2 = hub_add_marker(
        stream="cam1",
        label="Marca 2",
        pre_roll=15,
        duration=30,
        recordings_dir=str(rec_dir),
        markers_file=markers_file,
        now_ts=utc_start.timestamp() + 140,
    )
    assert rc1 == 0 and m1 is not None
    assert rc2 == 0 and m2 is not None
    assert m1["offset_sec"] == 95 and m1["clip_start"] == 80
    assert m2["offset_sec"] == 140 and m2["clip_start"] == 125
    assert m1["output_path"] != m2["output_path"]
    assert "/clips/" in str(m1["output_path"])
    assert "-o " in str(m1["clip_cmd"])

