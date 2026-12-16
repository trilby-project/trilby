"""Tests for `trilby audio`, `trilby extract`, `trilby mic`, `trilby hub`, and Cockpit plugin."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from trilby.audio import TONE_CHAINS, _trim_args, run_audio
from trilby.cockpit_plugin import (
    cockpit_install,
    cockpit_uninstall,
    render_cockpit_html,
    render_cockpit_manifest,
)
from trilby.extract import run_extract
from trilby.hub import (
    _mask_url_credentials,
    _normalize_duration,
    _render_mediamtx_yml,
    _select_runtime,
    _validate_stream_name,
    get_cameras_data,
    hub_add_camera,
    hub_remove_camera,
)
from trilby.mic import NODE_DESCRIPTION, _render_pipewire_conf


def test_audio_tone_presets_and_trim_args() -> None:
    assert set(TONE_CHAINS.keys()) == {"raw", "natural", "warm", "radio"}
    assert TONE_CHAINS["raw"] is None
    for preset in ("natural", "warm", "radio"):
        chain = TONE_CHAINS[preset]
        assert chain is not None
        assert "loudnorm=I=-16" in chain
        assert "highpass=f=70" in chain

    assert _trim_args(None, None) == []
    assert _trim_args("5", "15") == ["-ss", "5", "-t", "15"]
    assert run_audio("/nonexistent/audio.wav") == 1


def test_extract_missing_file_returns_error() -> None:
    assert run_extract("/nonexistent/video.mp4") == 1


def test_mic_pipewire_conf_rendering() -> None:
    so_path = Path("/home/user/.local/share/trilby/ladspa/libdeep_filter_ladspa.so")

    raw_conf = _render_pipewire_conf(so_path, atten_lim=85, tone="raw")
    assert f'node.description = "{NODE_DESCRIPTION}"' in raw_conf
    assert f'plugin = "{so_path}"' in raw_conf
    assert '"Attenuation Limit (dB)" = 85' in raw_conf
    assert "bq_highpass" not in raw_conf

    warm_conf = _render_pipewire_conf(so_path, atten_lim=80, tone="warm")
    assert "bq_highpass" in warm_conf
    assert "eq_body" in warm_conf
    assert "links = [" in warm_conf

    radio_conf = _render_pipewire_conf(so_path, atten_lim=85, tone="radio")
    for stage in ("eq_hp", "eq_body", "eq_mud", "eq_pres", "eq_air"):
        assert stage in radio_conf


def test_hub_mediamtx_yml_and_runtime_selection() -> None:
    cameras = {
        "cam_patio": {
            "source": "rtsp://admin:secret@192.168.0.50:554/stream1",
            "retention": "7d",
            "record": True,
            "on_demand": True,
        }
    }
    yml = _render_mediamtx_yml(
        "/recordings",
        segment_duration="12m",
        default_retention="24h",
        cameras=cameras,
    )
    assert "api: yes" in yml
    assert "apiAddress: 127.0.0.1:9997" in yml
    assert "srtAddress: :8890" in yml
    assert "webrtcLocalUDPAddress: :8189" in yml
    assert "webrtcLocalTCPAddress: :8189" in yml
    assert "hlsVariant: lowLatency" in yml
    assert "recordFormat: fmp4" in yml
    assert "recordSegmentDuration: 12m" in yml
    assert "recordDeleteAfter: 24h" in yml
    assert "recordPath: /recordings/%path/%Y-%m-%d_%H-%M-%S" in yml
    assert "  cam_patio:" in yml
    assert '    source: "rtsp://admin:secret@192.168.0.50:554/stream1"' in yml
    assert "    sourceOnDemand: no" in yml  # forced 'no' when record=True
    assert "    record: yes" in yml
    assert "    recordDeleteAfter: 168h" in yml  # 7d -> 168h

    assert _select_runtime("podman") == "podman"
    assert _select_runtime("native") == "native"


def test_hub_ip_camera_helpers_and_persistence(tmp_path: Path) -> None:
    assert _normalize_duration("7d") == "168h"
    assert _normalize_duration("24h") == "24h"
    assert _normalize_duration("0s") == "0s"
    assert _normalize_duration("forever") == "0s"
    with pytest.raises(ValueError):
        _normalize_duration("invalid")

    assert _validate_stream_name("cam_patio") == "cam_patio"
    with pytest.raises(ValueError):
        _validate_stream_name("all_others")
    with pytest.raises(ValueError):
        _validate_stream_name("../bad")

    assert (
        _mask_url_credentials("rtsp://admin:s3cr3t@192.168.0.50:554/h264")
        == "rtsp://admin:***@192.168.0.50:554/h264"
    )
    assert _mask_url_credentials("rtsp://192.168.0.50:554/h264") == "rtsp://192.168.0.50:554/h264"

    cams_file = tmp_path / "cameras.json"
    # Use unreachable port so test never hits a live local MediaMTX instance
    rc_add = hub_add_camera(
        "cam_frente",
        "rtsp://user:pass@192.168.0.60:554/live",
        retention="3d",
        record=True,
        api_base="http://127.0.0.1:1",
        cameras_file=cams_file,
    )
    assert rc_add == 0

    cams = get_cameras_data(api_base="http://127.0.0.1:1", live_paths={}, cameras_file=cams_file)
    assert len(cams) == 1
    assert cams[0]["name"] == "cam_frente"
    assert cams[0]["source_masked"] == "rtsp://user:***@192.168.0.60:554/live"
    assert cams[0]["retention"] == "72h"
    assert cams[0]["record"] is True
    assert cams[0]["on_demand"] is False

    # Bad URL scheme rejected
    assert hub_add_camera("cam_bad", "ftp://192.168.0.60/video", cameras_file=cams_file) == 1

    # Remove camera
    rc_rm = hub_remove_camera("cam_frente", api_base="http://127.0.0.1:1", cameras_file=cams_file)
    assert rc_rm == 0
    assert get_cameras_data(api_base="http://127.0.0.1:1", live_paths={}, cameras_file=cams_file) == []


def test_cockpit_plugin_render_and_install(tmp_path: Path) -> None:
    manifest = json.loads(render_cockpit_manifest())
    assert manifest["menu"]["index"]["label"] == "Trilby Hub"
    assert "frame-src" in manifest["content-security-policy"]

    html = render_cockpit_html()
    assert "../base1/cockpit.js" in html
    assert "Multiview Mosaic" in html
    assert "IP Cameras" in html

    plugin_dir = tmp_path / "trilby-hub"
    assert cockpit_install(target_dir=plugin_dir) == 0
    assert (plugin_dir / "manifest.json").is_file()
    assert (plugin_dir / "index.html").is_file()

    assert cockpit_uninstall(target_dir=plugin_dir) == 0
    assert not plugin_dir.exists()
