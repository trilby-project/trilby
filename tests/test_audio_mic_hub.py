"""Tests for `trilby audio`, `trilby extract`, `trilby mic`, and `trilby hub`."""

from __future__ import annotations

from pathlib import Path

from trilby.audio import TONE_CHAINS, _trim_args, run_audio
from trilby.extract import run_extract
from trilby.hub import _render_mediamtx_yml, _select_runtime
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
    yml = _render_mediamtx_yml("/recordings", segment_duration="12m")
    assert "api: yes" in yml
    assert "apiAddress: 127.0.0.1:9997" in yml
    assert "srtAddress: :8890" in yml
    assert "webrtcLocalUDPAddress: :8189" in yml
    assert "webrtcLocalTCPAddress: :8189" in yml
    assert "hlsVariant: lowLatency" in yml
    assert "recordFormat: fmp4" in yml
    assert "recordSegmentDuration: 12m" in yml
    assert "recordPath: /recordings/%path/%Y-%m-%d_%H-%M-%S" in yml

    assert _select_runtime("podman") == "podman"
    assert _select_runtime("native") == "native"
