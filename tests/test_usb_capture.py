"""Tests for direct V4L2 USB webcam & HDMI capture card ingest (`trilby hub add-usb` / `usb`)."""

from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from trilby.hub import (
    _build_usb_ffmpeg_cmd,
    create_hub_http_server,
    get_usb_sources_data,
    hub_add_usb,
    hub_usb_remove,
)
from trilby.hub.usb_capture import _validate_bitrate, _validate_size, _validate_v4l2_device


def test_encoders_regex_parses_ffmpeg_flags() -> None:
    from trilby.encoders import _ENC_LINE_RE

    for line, expected in (
        (" V....D libx264              libx264 H.264", "libx264"),
        (" V....D libopenh264          OpenH264 H.264", "libopenh264"),
        (" V....D h264_vaapi           H.264/AVC (VAAPI)", "h264_vaapi"),
        (" V.S..D mpeg4                MPEG-4 part 2", "mpeg4"),
        (" V....D libvpx-vp9           libvpx VP9", "libvpx-vp9"),
    ):
        m = _ENC_LINE_RE.match(line)
        assert m is not None and m.group(1) == expected


def test_usb_validators_reject_invalid_inputs() -> None:
    assert _validate_v4l2_device("/dev/video0") == "/dev/video0"
    with pytest.raises(ValueError):
        _validate_v4l2_device("/dev/sda1")
    with pytest.raises(ValueError):
        _validate_v4l2_device("/dev/video0; rm -rf /")

    assert _validate_size("1920x1080") == "1920x1080"
    with pytest.raises(ValueError):
        _validate_size("fullhd")

    assert _validate_bitrate("6000k") == "6000k"
    with pytest.raises(ValueError):
        _validate_bitrate("fast")


def test_build_usb_ffmpeg_cmd_all_encoders() -> None:
    cmd_vaapi, enc_v = _build_usb_ffmpeg_cmd("ffmpeg", "/dev/video0", "hdmi1", encoder="vaapi", fps=30, input_format="yuyv")
    assert enc_v == "vaapi"
    assert "-vaapi_device" in cmd_vaapi
    assert "h264_vaapi" in cmd_vaapi
    assert "yuyv422" in cmd_vaapi
    assert "-bf" in cmd_vaapi and cmd_vaapi[cmd_vaapi.index("-bf") + 1] == "0"
    assert cmd_vaapi[-1] == "rtsp://127.0.0.1:8554/hdmi1"

    cmd_nv, enc_n = _build_usb_ffmpeg_cmd("ffmpeg", "/dev/video2", "cam_usb", encoder="nvenc", fps=60)
    assert enc_n == "nvenc"
    assert "h264_nvenc" in cmd_nv
    assert "-g" in cmd_nv and cmd_nv[cmd_nv.index("-g") + 1] == "120"

    cmd_cpu, enc_c = _build_usb_ffmpeg_cmd("ffmpeg", "/dev/video0", "cam_cpu", encoder="cpu", fps=30, audio="default")
    assert enc_c == "cpu"
    assert "yuv420p" in cmd_cpu
    assert "-f" in cmd_cpu and "pulse" in cmd_cpu
    assert "-an" not in cmd_cpu


def test_usb_persistence_crud(tmp_path: Path) -> None:
    usb_file = tmp_path / "usb.json"
    assert hub_add_usb("cam_usb", "/dev/video0", size="1280x720", fps=30, start_now=False, usb_file=usb_file) == 0
    items = get_usb_sources_data(usb_file=usb_file)
    assert len(items) == 1
    assert items[0]["name"] == "cam_usb"
    assert items[0]["device"] == "/dev/video0"
    assert items[0]["size"] == "1280x720"
    assert items[0]["running"] is False

    assert hub_usb_remove("cam_usb", usb_file=usb_file) == 0
    assert get_usb_sources_data(usb_file=usb_file) == []
    assert hub_usb_remove("missing", usb_file=usb_file) == 1


def test_http_ui_usb_endpoint_requires_token(tmp_path: Path, monkeypatch) -> None:
    import trilby.hub.usb_capture as usb_mod

    monkeypatch.setattr(usb_mod, "USB_FILE", tmp_path / "usb.json")
    server, token = create_hub_http_server("127.0.0.1", 0, csrf_token="usb-tok")
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/usb", headers={"Host": f"127.0.0.1:{port}"})
        assert conn.getresponse().status == 403
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/usb", headers={"Host": f"127.0.0.1:{port}", "X-Trilby-Token": token})
        resp = conn.getresponse()
        data = json.loads(resp.read().decode())
        conn.close()
        assert resp.status == 200
        assert "detected" in data and "sources" in data
    finally:
        server.shutdown()
        server.server_close()
