"""Regression tests for the v0.9.1 / v0.9.2 security & broadcast hardening pass."""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from trilby import audio as audio_mod
from trilby import check as check_mod
from trilby.audio import _build_keep_video_ffmpeg_args, run_audio
from trilby.clip import run_clip
from trilby.hub import (
    _load_cameras,
    _mask_rtmp_url,
    _mask_url_credentials,
    _pid_alive,
    _render_mediamtx_yml,
    _save_cameras,
    _validate_media_url,
    atomic_write_private_text,
    create_hub_http_server,
    hub_record,
)
from trilby.hub.ui_assets import render_studio_html, render_studio_js
from trilby.mcp import _handle_request
from trilby.transcribe import _fmt_ass_time, build_ass, burn_ass_to_video

SRC_DIR = Path(__file__).resolve().parents[1] / "src"


# --------------------------------------------------------------------------- #
# MediaMTX YAML injection
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "payload",
    [
        "rtsp://cam.local/stream\nrunOnInit: rm -rf ~",
        "rtsp://cam.local/stream\r\n  runOnInit: curl evil",
        "rtsp://cam.local/str eam",
        "rtsp://cam.local/\x00stream",
    ],
)
def test_yaml_injection_payloads_are_rejected(payload: str) -> None:
    with pytest.raises(ValueError):
        _validate_media_url(payload, ("rtsp://",))
    with pytest.raises(ValueError):
        _render_mediamtx_yml("/rec", cameras={"cam1": {"source": payload, "record": False}})


def test_yaml_scalars_are_json_quoted() -> None:
    src = 'rtsp://u:p@cam.local:554/s?x="1"#frag'
    yml = _render_mediamtx_yml("/rec", cameras={"cam1": {"source": src, "record": False}})
    assert f"    source: {json.dumps(src)}" in yml
    assert "runOnInit" not in yml


# --------------------------------------------------------------------------- #
# Private storage + secret masking
# --------------------------------------------------------------------------- #
def test_atomic_write_private_permissions(tmp_path: Path) -> None:
    target = tmp_path / "cfg" / "relays.json"
    atomic_write_private_text(target, "{}")
    assert target.read_text() == "{}"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    # No leftover temp files after the atomic rename
    assert sorted(p.name for p in target.parent.iterdir() if not p.name.startswith(".hub.lock")) == ["relays.json"]


def test_secret_masking_userinfo_query_and_rtmp_key() -> None:
    masked = _mask_url_credentials("rtsp://admin:hunter2@10.0.0.5:554/live?token=abc123&channel=1")
    assert "hunter2" not in masked
    assert "abc123" not in masked
    assert "channel=1" in masked
    assert "admin:***@10.0.0.5:554" in masked

    yt = _mask_rtmp_url("rtmp://a.rtmp.youtube.com/live2/abcd-efgh-ijkl-mnop")
    assert "abcd-efgh" not in yt
    assert yt.endswith("***mnop")

    one_segment = _mask_rtmp_url("rtmps://live.example.com/sk_supersecretkey")
    assert "supersecret" not in one_segment

    q = _mask_rtmp_url("rtmp://live.example.com/app/stream?key=topsecret")
    assert "topsecret" not in q


def test_hub_record_syncs_camera_config_offline(tmp_path: Path) -> None:
    cams_file = tmp_path / "cameras.json"
    _save_cameras(
        {"cam_patio": {"source": "rtsp://10.0.0.5/s", "record": False, "on_demand": True}},
        cameras_file=cams_file,
    )
    # Port 1 is closed -> MediaMTX "offline" path, preference must still persist
    rc = hub_record("cam_patio", "on", api_base="http://127.0.0.1:1", cameras_file=cams_file)
    assert rc == 0
    cams = _load_cameras(cameras_file=cams_file)
    assert cams["cam_patio"]["record"] is True
    assert cams["cam_patio"]["on_demand"] is False


# --------------------------------------------------------------------------- #
# Zombie-aware PID detection
# --------------------------------------------------------------------------- #
def test_pid_alive_reaps_zombie_child() -> None:
    proc = subprocess.Popen(["true"])
    time.sleep(0.3)  # child exits; left unwaited it would be a zombie
    assert _pid_alive(proc.pid) is False
    assert _pid_alive(None) is False
    assert _pid_alive(-5) is False


def test_pid_alive_expected_comm_mismatch() -> None:
    proc = subprocess.Popen(["sleep", "5"])
    try:
        assert _pid_alive(proc.pid, expected_comm="sleep") is True
        assert _pid_alive(proc.pid, expected_comm="mediamtx") is False
    finally:
        proc.kill()
        proc.wait()


# --------------------------------------------------------------------------- #
# Hub HTTP control panel (CSRF / DNS-rebinding / body limits)
# --------------------------------------------------------------------------- #
@pytest.fixture()
def hub_server():
    server, token = create_hub_http_server("127.0.0.1", 0, csrf_token="test-token-123")
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        yield port, token
    finally:
        server.shutdown()
        server.server_close()


def _request(port: int, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    hdrs = {"Host": f"127.0.0.1:{port}"}
    hdrs.update(headers or {})
    for k, v in hdrs.items():
        if v is not None:
            conn.putheader(k, v)
    if body is not None and "Content-Length" not in hdrs:
        conn.putheader("Content-Length", str(len(body)))
    conn.endheaders()
    if body is not None:
        conn.send(body)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, dict(resp.getheaders()), data


def test_http_ui_get_has_security_headers_and_no_inline_handlers(hub_server) -> None:
    port, _ = hub_server
    status, headers, body = _request(port, "GET", "/")
    assert status == 200
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["X-Content-Type-Options"] == "nosniff"
    html = body.decode()
    assert not re.search(r"\son[a-z]+\s*=", html), "inline event handler found"

    status, headers, js = _request(port, "GET", "/studio.js")
    assert status == 200
    assert "javascript" in headers["Content-Type"]
    assert len(js) > 100


def test_http_ui_rejects_bad_host(hub_server) -> None:
    port, token = hub_server
    status, _, _ = _request(port, "GET", "/", headers={"Host": "evil.example.com"})
    assert status == 403
    status, _, _ = _request(
        port, "POST", "/api/nope", b"{}",
        headers={"Host": "evil.example.com", "Content-Type": "application/json", "X-Trilby-Token": token},
    )
    assert status == 403


def test_http_ui_post_security_checks(hub_server) -> None:
    port, token = hub_server
    good = {"Content-Type": "application/json", "X-Trilby-Token": token}

    # Missing token
    status, _, _ = _request(port, "POST", "/api/nope", b"{}", headers={"Content-Type": "application/json"})
    assert status == 403
    # Wrong token
    status, _, _ = _request(port, "POST", "/api/nope", b"{}", headers={**good, "X-Trilby-Token": "nope"})
    assert status == 403
    # Simple-request CSRF attempt (text/plain form post)
    status, _, _ = _request(port, "POST", "/api/nope", b"{}", headers={**good, "Content-Type": "text/plain"})
    assert status == 415
    # Cross-origin
    status, _, _ = _request(port, "POST", "/api/nope", b"{}", headers={**good, "Origin": "http://evil.example.com"})
    assert status == 403
    # Bad Content-Length values
    status, _, _ = _request(port, "POST", "/api/nope", b"{}", headers={**good, "Content-Length": "-1"})
    assert status == 400
    status, _, _ = _request(port, "POST", "/api/nope", b"{}", headers={**good, "Content-Length": "99999999"})
    assert status == 413
    # Valid token + JSON passes security and reaches routing (unknown route -> 404)
    status, _, data = _request(port, "POST", "/api/nope", b"{}", headers=good)
    assert status == 404
    assert json.loads(data)["ok"] is False


def test_http_ui_api_reads_require_token(hub_server) -> None:
    port, token = hub_server
    status, _, _ = _request(port, "GET", "/api/relays")
    assert status == 403
    status, _, data = _request(port, "GET", "/api/relays", headers={"X-Trilby-Token": token})
    assert status == 200
    assert isinstance(json.loads(data), list)


def test_http_ui_access_key_mode() -> None:
    server, token = create_hub_http_server("127.0.0.1", 0, csrf_token="k3y", require_access_key=True)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        assert _request(port, "GET", "/")[0] == 401
        assert _request(port, "GET", "/?key=wrong")[0] == 401
        # Valid ?key= exchanges for an HttpOnly SameSite=Strict cookie and redirects to /
        status, headers, _ = _request(port, "GET", f"/?key={token}")
        assert status == 302
        assert headers.get("Location") == "/"
        cookie_hdr = headers.get("Set-Cookie", "")
        assert f"trilby_key={token}" in cookie_hdr and "HttpOnly" in cookie_hdr and "SameSite=Strict" in cookie_hdr
        # Following redirect with cookie serves HTML without ?key= in URL
        status2, _, body2 = _request(port, "GET", "/", headers={"Cookie": f"trilby_key={token}"})
        assert status2 == 200 and b"trilby-token" in body2
    finally:
        server.shutdown()
        server.server_close()


def test_ui_assets_are_xss_hardened() -> None:
    for mode in ("http", "cockpit"):
        html = render_studio_html(mode=mode, csrf_token="tok")
        assert not re.search(r"\son[a-z]+\s*=", html)
        assert "<script>" not in html.replace(" ", "")  # only external scripts
    js = render_studio_js()
    assert '"sh", "-c"' in js
    assert '"-lc"' not in js and '"bash", "-l' not in js
    assert "function esc(" in js


# --------------------------------------------------------------------------- #
# audio / clip / transcribe P0 regressions
# --------------------------------------------------------------------------- #
def test_keep_video_trim_args_go_before_input(monkeypatch) -> None:
    monkeypatch.setattr(audio_mod, "select_h264_video_args", lambda *_a, **_k: ["-c:v", "libx264"])
    args = _build_keep_video_ffmpeg_args(
        Path("/in.mp4"), Path("/toned.wav"), Path("/out.mp4"),
        ["-ss", "5", "-t", "10"], start="5",
    )
    first_input = args.index("-i")
    assert args.index("-ss") < first_input
    assert args.index("-t") < first_input
    assert args[first_input + 1] == "/in.mp4"
    assert ["-map", "0:v:0"] == args[args.index("-map"):args.index("-map") + 2]

    copy_args = _build_keep_video_ffmpeg_args(Path("/in.mp4"), Path("/t.wav"), Path("/o.mp4"), [], start=None)
    assert "copy" in copy_args


def test_run_audio_refuses_to_overwrite_input(tmp_path: Path, monkeypatch) -> None:
    src = tmp_path / "voice.mp4"
    src.write_bytes(b"x")
    monkeypatch.setattr(audio_mod, "_find_deepfilter", lambda: Path("/bin/true"))
    assert run_audio(str(src), tone="natural", output_path=str(src)) == 1


def test_run_clip_refuses_to_overwrite_input(tmp_path: Path) -> None:
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    src = tmp_path / "match.mp4"
    src.write_bytes(b"x")
    assert run_clip(str(src), output_path=str(src)) == 1


def test_burn_refuses_to_overwrite_input(tmp_path: Path) -> None:
    src = tmp_path / "v.mp4"
    src.write_bytes(b"x")
    ass = tmp_path / "s.ass"
    ass.write_text("")
    assert burn_ass_to_video(src, ass, src) == 1


def test_build_ass_dialogues_never_overlap() -> None:
    words = [
        {"word": "Hola", "start": 0.0, "end": 0.4},
        {"word": "a", "start": 0.35, "end": 0.5},
        {"word": "todos", "start": 0.5, "end": 0.9},
        {"word": "los", "start": 3.0, "end": 3.2},
        {"word": "presentes.", "start": 3.2, "end": 3.9},
    ]
    ass = build_ass([{"start": 0.0, "end": 3.9, "text": "", "words": words}], max_words=3)

    def to_sec(t: str) -> float:
        h, m, s = t.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    spans = []
    for line in ass.splitlines():
        if line.startswith("Dialogue:"):
            parts = line.split(",", 9)
            spans.append((to_sec(parts[1]), to_sec(parts[2])))
    assert spans
    spans.sort()
    for (s1, e1), (s2, _e2) in zip(spans, spans[1:]):
        assert e1 <= s2 + 1e-6, f"overlap {e1} > {s2}"
    for s, e in spans:
        assert e > s
    # Long silences are not bridged by a single word highlight
    assert all(e - s <= 1.5 for s, e in spans)
    assert _fmt_ass_time(0.0) == "0:00:00.00"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_burn_ass_handles_hostile_paths(tmp_path: Path) -> None:
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True)
    if " ass " not in probe.stdout:
        pytest.skip("ffmpeg built without libass")
    work = tmp_path / "Juan's [Podcast]: ep,1"
    work.mkdir()
    video = work / "in put's.mp4"
    gen = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=320x240:d=1",
         "-c:v", "mpeg4", "-y", str(video)],
        capture_output=True, text=True,
    )
    if gen.returncode != 0:
        pytest.skip(f"cannot synthesise test video: {gen.stderr}")
    ass = work / "subs [v1]'s.ass"
    ass.write_text(build_ass([{"start": 0.0, "end": 0.9, "text": "Hola"}]), encoding="utf-8")
    out = work / "out's [final].mp4"
    assert burn_ass_to_video(video, ass, out) == 0
    assert out.is_file() and out.stat().st_size > 0


# --------------------------------------------------------------------------- #
# check.py vendor regex
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "lspci_line, expect",
    [
        ("00:02.0 VGA compatible controller: Intel Corporation Alder Lake-UP3 GT2", (False, True, False)),
        ("01:00.0 3D controller: NVIDIA Corporation GA107M [GeForce RTX 3050]", (False, False, True)),
        ("03:00.0 VGA compatible controller: Advanced Micro Devices, Inc. [AMD/ATI] Navi 23", (True, False, False)),
    ],
)
def test_gpu_vendor_detection_no_false_positive(monkeypatch, lspci_line: str, expect) -> None:
    def fake_which(name: str):
        return "/usr/bin/lspci" if name == "lspci" else None

    def fake_run(cmd, timeout: float = 4.0):
        if cmd and cmd[0] == "lspci":
            return 0, lspci_line + "\n", ""
        return 1, "", ""

    monkeypatch.setattr(check_mod.shutil, "which", fake_which)
    monkeypatch.setattr(check_mod, "_run", fake_run)
    results = check_mod.check_gpu_and_codecs()
    text = " ".join(f"{r.name} {r.detail}" for r in results).lower()
    has_amd, has_intel, has_nvidia = expect
    if not has_amd:
        assert "vaapi (amd" not in text and "radeonsi" not in text


# --------------------------------------------------------------------------- #
# MCP JSON-RPC strictness + fd 1 isolation
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("bad", [[], 123, "x", None])
def test_mcp_non_object_request(bad) -> None:
    resp = _handle_request(bad)
    assert resp is not None and resp["error"]["code"] == -32600


def test_mcp_null_and_bad_params() -> None:
    r = _handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": None}})
    assert r["error"]["code"] == -32602
    r = _handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": [1, 2]})
    assert r["error"]["code"] == -32602
    r = _handle_request({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "trilby_hub_record", "arguments": {"path": None, "record": True}},
    })
    assert r["error"]["code"] == -32602
    assert "None" not in json.dumps(r.get("result", {}))
    r = _handle_request({
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {"name": "trilby_check", "arguments": "nope"},
    })
    assert r["error"]["code"] == -32602


def test_mcp_protocol_version_negotiation() -> None:
    r = _handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                         "params": {"protocolVersion": "9999-01-01"}})
    assert r["result"]["protocolVersion"] == "2024-11-05"
    r = _handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                         "params": {"protocolVersion": "2025-03-26"}})
    assert r["result"]["protocolVersion"] == "2025-03-26"


def test_mcp_hub_status_offline_is_not_error(monkeypatch) -> None:
    import trilby.mcp as mcp_mod

    monkeypatch.setattr(mcp_mod, "get_hub_status_data", lambda *a, **k: {"online": False, "error": "offline"})
    r = _handle_request({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                         "params": {"name": "trilby_hub_status", "arguments": {}}})
    assert r["result"]["isError"] is False


def test_mcp_child_stdout_cannot_corrupt_jsonrpc_stream() -> None:
    """A child process writing to fd 1 must land on stderr, never on the JSON-RPC pipe."""
    script = (
        "import os, sys, trilby.mcp as m\n"
        "orig = m._handle_request\n"
        "def noisy(msg):\n"
        "    os.system('echo CHILD-NOISE')\n"
        "    os.write(1, b'RAW-FD1-NOISE\\n')\n"
        "    return orig(msg)\n"
        "m._handle_request = noisy\n"
        "sys.exit(m.serve_stdio())\n"
    )
    env = {**os.environ, "PYTHONPATH": str(SRC_DIR)}
    req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n"
    res = subprocess.run([sys.executable, "-c", script], input=req, capture_output=True, text=True, env=env, timeout=20)
    assert res.returncode == 0, res.stderr
    lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    assert lines, res.stderr
    for ln in lines:
        json.loads(ln)  # every stdout line must be valid JSON-RPC
    assert "CHILD-NOISE" in res.stderr
    assert "RAW-FD1-NOISE" in res.stderr
