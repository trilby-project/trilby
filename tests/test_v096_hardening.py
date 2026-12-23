"""Regression and security tests for Trilby v0.9.6 hardening (P0 + P1 audit fixes)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

from trilby.audio import run_audio
from trilby.check import check_gpu_and_codecs
from trilby.encoders import download_verified_binary, resolve_audio_output_path
from trilby.hub.http_ui import _call_capturing_output, create_hub_http_server
from trilby.hub.markers import (
    _probe_media_duration,
    get_markers_data,
    hub_add_marker,
    hub_render_marker,
)
from trilby.hub.runtime import (
    _pid_alive,
    _proc_start_time,
    hub_set_recordings_dir,
    hub_stop,
    list_directories_data,
    terminate_pid_gracefully,
)
from trilby.hub.storage import _load_json_dict, open_private_log, update_json_dict
from trilby.hub.streams import get_relays_data, hub_relay_add, hub_relay_remove
from trilby.hub.usb_capture import (
    _validate_audio_source,
    _validate_bitrate,
    _validate_encoder,
    _validate_input_format,
    _validate_size,
)
from trilby.mcp import _handle_request
from trilby.mic import install_mic_plugin


def test_p0_5_download_verified_binary_requires_sha256(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="SHA-256"):
        download_verified_binary("https://example.invalid/bin", tmp_path / "out", expected_sha256=None)
    with pytest.raises(ValueError, match="SHA-256"):
        download_verified_binary("https://example.invalid/bin", tmp_path / "out", expected_sha256="   ")


def test_p0_5_mic_plugin_rejects_unpinned_arch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("platform.machine", lambda: "aarch64")
    monkeypatch.setattr("trilby.mic.LADSPA_SO", tmp_path / "libdeep_filter_ladspa.so")
    rc = install_mic_plugin()
    assert rc == 1
    assert not (tmp_path / "libdeep_filter_ladspa.so").exists()


def test_p0_3_pid_starttime_and_sigkill_escalation() -> None:
    # Spawn a process that explicitly ignores SIGTERM so terminate_pid_gracefully must escalate to SIGKILL.
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)",
        ],
        start_new_session=True,
    )
    try:
        time.sleep(0.15)
        real_start = _proc_start_time(proc.pid)
        assert real_start is not None
        assert _pid_alive(proc.pid, expected_starttime=real_start) is True
        # Simulated PID reuse: mismatched starttime must be rejected
        assert _pid_alive(proc.pid, expected_starttime=real_start + 99999) is False

        stopped = terminate_pid_gracefully(proc.pid, expected_starttime=real_start, pgid=True, timeout=0.4)
        assert stopped is True
        assert _pid_alive(proc.pid) is False
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)


def test_p0_2_relay_add_update_and_remove_kill_supervisor(tmp_path: Path) -> None:
    relays_file = tmp_path / "relays.json"

    def _spawn_dummy_supervisor() -> subprocess.Popen[bytes]:
        # Include "relay_supervisor" in argv so _pid_alive(..., expected_comm="relay_supervisor") matches
        return subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)", "relay_supervisor"],
            start_new_session=True,
        )

    p1 = _spawn_dummy_supervisor()
    try:
        time.sleep(0.15)
        s1 = _proc_start_time(p1.pid)
        relays_file.write_text(
            json.dumps(
                {
                    "yt": {
                        "stream": "cam1",
                        "url": "rtmp://a.rtmp.youtube.com/live2/old-key",
                        "audio_copy": False,
                        "pid": p1.pid,
                        "proc_starttime": s1,
                        "status": "streaming",
                    }
                }
            ),
            encoding="utf-8",
        )
        # Updating URL must stop the running supervisor (no orphan!)
        rc = hub_relay_add("yt", "cam1", "rtmp://a.rtmp.youtube.com/live2/new-key", relays_file=relays_file)
        assert rc == 0
        assert _pid_alive(p1.pid, expected_starttime=s1) is False
    finally:
        if p1.poll() is None:
            p1.kill()
            p1.wait(timeout=2)

    p2 = _spawn_dummy_supervisor()
    try:
        time.sleep(0.15)
        s2 = _proc_start_time(p2.pid)
        update_json_dict(
            relays_file,
            lambda d: d["yt"].update({"pid": p2.pid, "proc_starttime": s2, "status": "streaming"}),
        )
        rc = hub_relay_remove("yt", relays_file=relays_file)
        assert rc == 0
        assert _pid_alive(p2.pid, expected_starttime=s2) is False
        assert get_relays_data(relays_file=relays_file) == []
    finally:
        if p2.poll() is None:
            p2.kill()
            p2.wait(timeout=2)


def test_p0_4_concurrent_output_capture_isolation() -> None:
    results: dict[int, str] = {}
    errors: list[Exception] = []

    def _worker(idx: int) -> None:
        try:
            def _emit() -> int:
                print(f"msg-{idx}", file=sys.stderr)
                time.sleep(0.01)
                return idx

            val, captured = _call_capturing_output(_emit)
            assert val == idx
            results[idx] = captured
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    assert not errors
    for i in range(6):
        assert results[i] == f"msg-{i}"


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="ffmpeg/ffprobe required")
def test_p0_1_cross_block_marker_render(tmp_path: Path) -> None:
    rec_dir = tmp_path / "recs"
    cam_dir = rec_dir / "cam1"
    cam_dir.mkdir(parents=True)
    prev_mp4 = cam_dir / "2026-12-22_10-00-00.mp4"
    curr_mp4 = cam_dir / "2026-12-22_10-00-06.mp4"

    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg is not None
    for out_p, color in ((prev_mp4, "blue"), (curr_mp4, "red")):
        res = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", f"color=c={color}:s=320x180:d=6:r=25",
                "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                "-t", "6",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "25",
                "-c:a", "aac", "-b:a", "96k",
                str(out_p),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            pytest.skip(f"ffmpeg could not synthesize test fMP4: {res.stderr}")

    markers_file = tmp_path / "markers.json"
    # Simulate marker dropped 2s into curr_mp4 with pre_roll=5s -> needs 3s from prev_mp4 + 3s from curr_mp4
    curr_start_ts = time.mktime((2026, 12, 22, 10, 0, 6, 0, 0, -1))
    rc, entry = hub_add_marker(
        stream="cam1",
        label="CrossBlock",
        pre_roll=5,
        duration=6,
        recordings_dir=str(rec_dir),
        markers_file=markers_file,
        now_ts=curr_start_ts + 2.0,
    )
    assert rc == 0 and entry is not None
    assert entry["prev_file"] == str(prev_mp4)
    assert get_markers_data(limit=0, markers_file=markers_file) == []

    rc_render, out_clip = hub_render_marker(
        marker_id=entry["id"],
        layout="crop",
        subs=False,
        clean_audio=False,
        markers_file=markers_file,
    )
    assert rc_render == 0 and out_clip is not None
    out_path = Path(out_clip)
    assert out_path.is_file()
    dur = _probe_media_duration(out_path)
    assert dur is not None and dur >= 4.5


def test_p1_1_corrupt_json_quarantine_and_update_json_dict(tmp_path: Path) -> None:
    bad_file = tmp_path / "relays.json"
    bad_file.write_text("{corrupt json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        _load_json_dict(bad_file)
    assert not bad_file.exists()
    quarantined = list(tmp_path.glob("relays.json.corrupt-*"))
    assert len(quarantined) == 1

    good_file = tmp_path / "state.json"
    update_json_dict(good_file, lambda d: d.__setitem__("a", 1))
    update_json_dict(good_file, lambda d: d.__setitem__("b", 2))
    assert _load_json_dict(good_file) == {"a": 1, "b": 2}


def test_p1_3_http_strict_booleans_and_rfc9110_range(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clips_dir = tmp_path / "clips"
    clips_dir.mkdir()
    clip_file = clips_dir / "sample_clip.mp4"
    clip_file.write_bytes(b"0123456789ABCDEF")
    outside_file = tmp_path / "secret.mp4"
    outside_file.write_bytes(b"SECRET")
    symlink_clip = clips_dir / "escape.mp4"
    symlink_clip.symlink_to(outside_file)
    monkeypatch.setattr(
        "trilby.hub.http_ui.get_markers_data",
        lambda limit=500: [
            {
                "id": "m1",
                "recordings_dir": str(tmp_path),
                "rendered_files": [str(clip_file), str(symlink_clip)],
            }
        ],
    )

    server, token = create_hub_http_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        # 1) String "false" for boolean `record` must be rejected with 400
        req_bad_bool = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/cameras/add",
            data=json.dumps({"name": "cam1", "source": "rtsp://127.0.0.1/s", "record": "false"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Trilby-Token": token},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_bad_bool, timeout=3)
        assert exc_info.value.code == 400

        # 2) Suffix Range: bytes=-4 -> 206 with last 4 bytes
        req_suffix = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/clips/stream?id=m1&file=sample_clip.mp4",
            headers={"X-Trilby-Token": token, "Range": "bytes=-4"},
        )
        with urllib.request.urlopen(req_suffix, timeout=3) as resp:
            assert resp.status == 206
            assert resp.headers.get("Content-Range") == "bytes 12-15/16"
            assert resp.read() == b"CDEF"

        # 3) Out-of-bounds Range: bytes=999-1000 -> 416 with Content-Range: bytes */16
        req_oob = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/clips/stream?id=m1&file=sample_clip.mp4",
            headers={"X-Trilby-Token": token, "Range": "bytes=999-1000"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc_oob:
            urllib.request.urlopen(req_oob, timeout=3)
        assert exc_oob.value.code == 416
        assert exc_oob.value.headers.get("Content-Range") == "bytes */16"

        # 4) P1-06: Symlink escaping clips/ must be rejected with 403
        req_escape = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/clips/stream?id=m1&file=escape.mp4",
            headers={"X-Trilby-Token": token},
        )
        with pytest.raises(urllib.error.HTTPError) as exc_esc:
            urllib.request.urlopen(req_escape, timeout=3)
        assert exc_esc.value.code == 403
    finally:
        server.shutdown()
        server.server_close()
        t.join(timeout=3)


def test_p1_7_usb_strict_validators() -> None:
    assert _validate_size("1920x1080") == "1920x1080"
    with pytest.raises(ValueError):
        _validate_size("000x000")
    assert _validate_bitrate("6000k") == "6000k"
    with pytest.raises(ValueError):
        _validate_bitrate("10k")
    assert _validate_input_format("mjpeg") == "mjpeg"
    with pytest.raises(ValueError):
        _validate_input_format("raw_invalid")
    assert _validate_encoder("vaapi") == "vaapi"
    with pytest.raises(ValueError):
        _validate_encoder("bogus")
    assert _validate_audio_source("default") == "default"
    with pytest.raises(ValueError):
        _validate_audio_source("-an")


def test_p1_12_check_vaapi_requires_zero_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "trilby.check.shutil.which",
        lambda name: f"/usr/bin/{name}" if name in {"lspci", "vainfo", "ffmpeg"} else None,
    )
    monkeypatch.setattr("trilby.check.os.path.isdir", lambda p: True if p == "/dev/dri" else os.path.isdir(p))
    monkeypatch.setattr("trilby.check.os.listdir", lambda p: ["renderD128"] if p == "/dev/dri" else os.listdir(p))

    def _fake_run(cmd: list[str], timeout: float = 5.0) -> tuple[int, str, str]:
        if cmd[0] == "lspci":
            return 0, "00:02.0 VGA compatible controller: Intel Corporation UHD Graphics 770", ""
        if cmd[0] == "vainfo":
            return 1, "VAProfileH264High: VAEntrypointEncSlice", "error initializing VA"
        if cmd[0] == "ffmpeg":
            return 0, " V....D h264_vaapi  H.264/AVC (VAAPI)", ""
        return 1, "", ""

    monkeypatch.setattr("trilby.check._run", _fake_run)
    results = check_gpu_and_codecs()
    vaapi_rows = [r for r in results if "VA-API" in r.name]
    assert all(r.status != "OK" for r in vaapi_rows)
    ff_rows = [r for r in results if "FFmpeg" in r.name]
    assert ff_rows and all(r.status != "OK" for r in ff_rows)


def test_p1_13_mcp_enforces_additional_properties_and_enum() -> None:
    resp_unknown = _handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "trilby_check", "arguments": {"unexpected_flag": True}},
        }
    )
    assert resp_unknown is not None
    assert resp_unknown["error"]["code"] == -32602

    resp_bad_enum = _handle_request(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "trilby_audio", "arguments": {"input_file": "/tmp/a.mp4", "tone": "bogus"}},
        }
    )
    assert resp_bad_enum is not None
    assert resp_bad_enum["error"]["code"] == -32602


def test_p2_02_open_private_log_rotates_on_size_limit(tmp_path: Path) -> None:
    log_p = tmp_path / "relay.log"
    with open_private_log(log_p, max_bytes=32) as fh:
        fh.write(b"x" * 40)
    with open_private_log(log_p, max_bytes=32) as fh:
        fh.write(b"new\n")
    rotated = tmp_path / "relay.log.1"
    assert rotated.is_file() and rotated.read_bytes() == b"x" * 40
    assert log_p.read_bytes() == b"new\n"


def test_p1_01_and_p1_02_hub_stop_podman_error_and_native_pid_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid_file = tmp_path / "mediamtx.pid"
    state_file = tmp_path / "state.json"
    relays_file = tmp_path / "relays.json"
    usb_file = tmp_path / "usb.json"
    monkeypatch.setattr("trilby.hub.runtime.PID_FILE", pid_file)
    monkeypatch.setattr("trilby.hub.runtime._load_state", lambda: {})
    monkeypatch.setattr("trilby.hub.runtime._save_state", lambda s: None)
    monkeypatch.setattr("trilby.hub.runtime._load_relays", lambda: {})
    monkeypatch.setattr("trilby.hub.usb_capture._load_usb_sources", lambda: {})

    # P1-02: Podman error other than "no such container" must return exit code 1
    monkeypatch.setattr("trilby.hub.runtime.shutil.which", lambda name: "/usr/bin/podman" if name == "podman" else None)

    class _FakeRes:
        returncode = 125
        stderr = "Error: permission denied connecting to podman socket"

    monkeypatch.setattr("trilby.hub.runtime.subprocess.run", lambda *a, **kw: _FakeRes())
    assert hub_stop() == 1

    # P1-01: Native JSON PID_FILE with proc_starttime calls terminate_pid_gracefully
    monkeypatch.setattr("trilby.hub.runtime.shutil.which", lambda name: None)
    pid_file.write_text(json.dumps({"pid": 42424, "proc_starttime": 123456}), encoding="utf-8")
    called: list[tuple[int, int | None]] = []
    monkeypatch.setattr(
        "trilby.hub.runtime._pid_alive",
        lambda pid, expected_comm=None, expected_starttime=None: pid == 42424 and expected_starttime == 123456,
    )
    monkeypatch.setattr(
        "trilby.hub.runtime.terminate_pid_gracefully",
        lambda pid, **kw: (called.append((pid, kw.get("expected_starttime"))) or True),
    )
    assert hub_stop() == 0
    assert called == [(42424, 123456)]
    assert not pid_file.exists()


def test_p1_04_recordings_dir_and_fs_list_confined_to_allowed_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("trilby.hub.runtime._load_state", lambda: {})
    monkeypatch.setattr("trilby.hub.runtime._save_state", lambda s: None)
    monkeypatch.setattr("trilby.hub.runtime._api_request", lambda *a, **kw: (0, {}))

    # System paths like /etc must be rejected by hub_set_recordings_dir
    assert hub_set_recordings_dir("/etc/trilby-forbidden-test") == 1
    # User/tmp storage paths are allowed
    ok_dir = tmp_path / "my_recs"
    assert hub_set_recordings_dir(str(ok_dir)) == 0
    assert ok_dir.is_dir()

    # list_directories_data must clamp /etc back to user's home
    listed = list_directories_data("/etc")
    assert listed["path"] == str(Path.home().resolve())


def test_v097_audio_early_tone_validation_and_mp3_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Invalid tone must fail immediately without touching DeepFilterNet
    sample = tmp_path / "in.wav"
    sample.write_bytes(b"RIFF")
    monkeypatch.setattr("trilby.audio._find_deepfilter", lambda: (_ for _ in ()).throw(AssertionError("should not run")))
    assert run_audio(str(sample), tone="invalid_preset") == 1

    # When libmp3lame is missing (ffmpeg-free), .mp3 output path rewrites cleanly to .m4a
    monkeypatch.setattr("trilby.encoders.get_ffmpeg_encoders", lambda ffmpeg_bin="ffmpeg": {"aac", "libopus"})
    rewritten, changed = resolve_audio_output_path(tmp_path / "voice.mp3")
    assert changed is True and rewritten == tmp_path / "voice.m4a"

    # When libmp3lame is present, .mp3 stays .mp3
    monkeypatch.setattr("trilby.encoders.get_ffmpeg_encoders", lambda ffmpeg_bin="ffmpeg": {"libmp3lame", "aac"})
    kept, changed2 = resolve_audio_output_path(tmp_path / "voice.mp3")
    assert changed2 is False and kept == tmp_path / "voice.mp3"
