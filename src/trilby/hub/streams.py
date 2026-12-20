"""Stream status, fMP4 recording control, IP camera manager, and RTMP multistream relays."""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from typing import Any
import urllib.parse

from trilby.hub.runtime import (
    _api_request,
    _detect_lan_ip,
    _detect_tailscale_ip,
    _pid_alive,
    reap_children,
)
from trilby.hub.storage import (
    ALLOWED_RELAY_SCHEMES,
    ALLOWED_SOURCE_SCHEMES,
    DEFAULT_API_BASE,
    RELAYS_LOG_DIR,
    open_private_log,
    _get_recordings_dir_str,
    _get_segment_duration_str,
    _load_cameras,
    _load_relays,
    _mask_rtmp_url,
    _mask_url_credentials,
    _normalize_duration,
    _save_cameras,
    _save_relays,
    _validate_media_url,
    _validate_stream_name,
)


def get_hub_status_data(api_base: str = DEFAULT_API_BASE) -> dict[str, Any]:
    """Query MediaMTX REST API and return normalized status dictionary."""
    code, paths_resp = _api_request("GET", "/v3/paths/list", api_base=api_base)
    if code != 200:
        return {
            "online": False,
            "api_base": api_base,
            "error": paths_resp.get("error", f"HTTP {code}"),
            "paths": [],
            "cameras": get_cameras_data(api_base=api_base, live_paths={}),
            "relays": get_relays_data(),
            "segment_duration": _get_segment_duration_str(),
            "lan_ip": _detect_lan_ip(),
            "tailscale_ip": _detect_tailscale_ip(),
            "recordings_dir": _get_recordings_dir_str(),
        }

    rec_map: dict[str, bool] = {}
    c_cfg, cfg_resp = _api_request("GET", "/v3/config/paths/list", api_base=api_base)
    if c_cfg == 200 and isinstance(cfg_resp, dict):
        for item in cfg_resp.get("items") or []:
            if isinstance(item, dict) and "name" in item:
                rec_map[str(item["name"])] = bool(item.get("record", False))

    paths_out: list[dict[str, Any]] = []
    live_map: dict[str, dict[str, Any]] = {}
    for item in (paths_resp.get("items") or []) if isinstance(paths_resp, dict) else []:
        name = str(item.get("name", ""))
        source = item.get("source") or {}
        readers = item.get("readers") or []
        entry = {
            "name": name,
            "ready": bool(item.get("ready", False)),
            "source_type": str(source.get("type", "none")) if isinstance(source, dict) else "none",
            "tracks": list(item.get("tracks") or []),
            "bytes_received": int(item.get("bytesReceived", 0)),
            "bytes_sent": int(item.get("bytesSent", 0)),
            "readers_count": len(readers),
            "recording": rec_map.get(name, False),
        }
        paths_out.append(entry)
        live_map[name] = entry

    return {
        "online": True,
        "api_base": api_base,
        "paths": paths_out,
        "cameras": get_cameras_data(api_base=api_base, live_paths=live_map, rec_map=rec_map),
        "relays": get_relays_data(),
        "segment_duration": _get_segment_duration_str(),
        "lan_ip": _detect_lan_ip(),
        "tailscale_ip": _detect_tailscale_ip(),
        "recordings_dir": _get_recordings_dir_str(),
    }


def hub_status(as_json: bool = False) -> int:
    data = get_hub_status_data()
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0 if data["online"] else 1

    if not data["online"]:
        print(f"Trilby Hub: OFFLINE ({data['error']})")
        print("Start it with: trilby hub up")
        return 1

    print(f"Trilby Hub: ONLINE ({data['api_base']})")
    print(f"  LAN IP:       {data['lan_ip']}")
    if data["tailscale_ip"]:
        print(f"  Tailscale IP: {data['tailscale_ip']}")
    print(f"  Recordings:   {data['recordings_dir']} (block: {data['segment_duration']})")

    paths = data["paths"]
    if not paths:
        print("\nActive streams: none (publish via SRT :8890, RTMP :1935 or WebRTC :8889)")
        return 0

    print(f"\nActive streams ({len(paths)}):")
    for p in paths:
        state = "LIVE" if p["ready"] else "IDLE"
        rec = " [REC]" if p["recording"] else ""
        mb_in = p["bytes_received"] / (1024 * 1024)
        print(
            f"  - {p['name']} [{state}]{rec} | src={p['source_type']} | "
            f"rx={mb_in:.1f} MB | readers={p['readers_count']}"
        )
    return 0


def hub_record(
    path_name: str,
    state: str,
    api_base: str = DEFAULT_API_BASE,
    cameras_file: Path | None = None,
) -> int:
    """Toggle native fMP4 recording on a MediaMTX path and keep IP camera config synchronized."""
    try:
        clean_name = _validate_stream_name(path_name)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    enabled = state.lower() in {"on", "true", "1", "start"}
    safe_name = urllib.parse.quote(clean_name, safe="")
    payload: dict[str, Any] = {"record": enabled}

    # If this path is a configured IP camera, sync cameras.json AND disable sourceOnDemand
    # when recording is enabled so MediaMTX actively pulls RTSP even with zero viewers.
    cameras = _load_cameras(cameras_file=cameras_file)
    if clean_name in cameras:
        cameras[clean_name]["record"] = enabled
        if enabled:
            cameras[clean_name]["on_demand"] = False
            payload["sourceOnDemand"] = False
        _save_cameras(cameras, cameras_file=cameras_file)

    code, resp = _api_request("PATCH", f"/v3/config/paths/patch/{safe_name}", payload, api_base=api_base)
    if code == 404:
        code, resp = _api_request("POST", f"/v3/config/paths/add/{safe_name}", payload, api_base=api_base)

    if code in (200, 201):
        status_str = "ON (fMP4)" if enabled else "OFF"
        print(f"Recording for '{clean_name}': {status_str}")
        if enabled:
            print(f"  Output directory: {_get_recordings_dir_str()}/{clean_name}/")
        return 0

    if code == 0 and clean_name in cameras:
        print(f"Recording preference for '{clean_name}' saved (MediaMTX is currently offline).")
        return 0

    print(f"ERROR toggling recording for '{clean_name}' (HTTP {code}): {resp}", file=sys.stderr)
    return 1


def get_cameras_data(
    api_base: str = DEFAULT_API_BASE,
    live_paths: dict[str, dict[str, Any]] | None = None,
    rec_map: dict[str, bool] | None = None,
    cameras_file: Path | None = None,
) -> list[dict[str, Any]]:
    """Return configured IP cameras merged with optional live MediaMTX state."""
    cameras = _load_cameras(cameras_file=cameras_file)
    if live_paths is None:
        live_paths = {}
        code, resp = _api_request("GET", "/v3/paths/list", api_base=api_base, timeout=1.5)
        if code == 200 and isinstance(resp, dict):
            for item in resp.get("items") or []:
                if isinstance(item, dict) and "name" in item:
                    live_paths[str(item["name"])] = {
                        "ready": bool(item.get("ready", False)),
                        "bytes_received": int(item.get("bytesReceived", 0)),
                        "readers_count": len(item.get("readers") or []),
                    }

    out: list[dict[str, Any]] = []
    for name, cfg in sorted(cameras.items()):
        live = live_paths.get(name, {})
        is_rec = rec_map[name] if (rec_map and name in rec_map) else bool(cfg.get("record", False))
        out.append(
            {
                "name": name,
                "source_masked": _mask_url_credentials(str(cfg.get("source", ""))),
                "retention": str(cfg.get("retention", "0s")),
                "record": is_rec,
                "on_demand": bool(cfg.get("on_demand", True)),
                "ready": bool(live.get("ready", False)),
                "bytes_received": int(live.get("bytes_received", 0)),
                "readers_count": int(live.get("readers_count", 0)),
            }
        )
    return out


def hub_add_camera(
    name: str,
    source: str,
    retention: str = "0s",
    record: bool = False,
    on_demand: bool = True,
    api_base: str = DEFAULT_API_BASE,
    cameras_file: Path | None = None,
) -> int:
    """Register an IP camera / pull source (RTSP/RTMP/SRT/HTTP) and hot-load into MediaMTX."""
    try:
        clean_name = _validate_stream_name(name)
        norm_ret = _normalize_duration(retention)
        clean_src = _validate_media_url(source, ALLOWED_SOURCE_SCHEMES)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    effective_on_demand = False if record else bool(on_demand)
    cameras = _load_cameras(cameras_file=cameras_file)
    cameras[clean_name] = {
        "source": clean_src,
        "retention": norm_ret,
        "record": bool(record),
        "on_demand": effective_on_demand,
    }
    _save_cameras(cameras, cameras_file=cameras_file)

    safe_name = urllib.parse.quote(clean_name, safe="")
    payload = {
        "source": clean_src,
        "sourceOnDemand": effective_on_demand,
        "record": bool(record),
        "recordDeleteAfter": norm_ret,
    }
    code, resp = _api_request("POST", f"/v3/config/paths/add/{safe_name}", payload, api_base=api_base)
    if code == 400:
        code, resp = _api_request("PATCH", f"/v3/config/paths/patch/{safe_name}", payload, api_base=api_base)

    masked = _mask_url_credentials(clean_src)
    print(f"IP Camera '{clean_name}' saved:")
    print(f"  Source:    {masked}")
    print(f"  Retention: {norm_ret} ({'keep forever' if norm_ret == '0s' else 'auto-delete older recordings'})")
    print(f"  Record:    {'ON (fMP4)' if record else 'OFF'} | On-Demand: {'yes' if effective_on_demand else 'no'}")
    if code in (200, 201):
        print("  MediaMTX:  hot-loaded live (no restart needed).")
    elif code == 0:
        print("  MediaMTX:  offline (will be loaded automatically on next `trilby hub up`).")
    else:
        print(f"  WARN: MediaMTX API returned HTTP {code}: {resp}", file=sys.stderr)
    return 0


def hub_remove_camera(
    name: str,
    api_base: str = DEFAULT_API_BASE,
    cameras_file: Path | None = None,
) -> int:
    """Remove a saved IP camera and unload it from MediaMTX if online."""
    try:
        clean_name = _validate_stream_name(name)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    cameras = _load_cameras(cameras_file=cameras_file)
    existed = clean_name in cameras
    if existed:
        del cameras[clean_name]
        _save_cameras(cameras, cameras_file=cameras_file)

    safe_name = urllib.parse.quote(clean_name, safe="")
    code, _ = _api_request("DELETE", f"/v3/config/paths/delete/{safe_name}", api_base=api_base)

    if not existed and code not in (200, 204):
        print(f"Camera '{clean_name}' was not configured.", file=sys.stderr)
        return 1

    print(f"IP Camera '{clean_name}' removed.")
    if code in (200, 204):
        print("  MediaMTX: unloaded live.")
    return 0


def hub_cameras(as_json: bool = False) -> int:
    """List all configured IP cameras."""
    cams = get_cameras_data()
    if as_json:
        print(json.dumps(cams, indent=2, ensure_ascii=False))
        return 0
    if not cams:
        print("No IP cameras configured yet.")
        print("Add one with: trilby hub add cam_patio rtsp://user:pass@192.168.0.50:554/stream1 --retention 7d")
        return 0
    print(f"Configured IP cameras ({len(cams)}):")
    for c in cams:
        state = "LIVE" if c["ready"] else "IDLE"
        rec = " [REC]" if c["record"] else ""
        print(
            f"  - {c['name']} [{state}]{rec} | ret={c['retention']} | "
            f"on_demand={'yes' if c['on_demand'] else 'no'} | {c['source_masked']}"
        )
    return 0


def get_relays_data(relays_file: Path | None = None) -> list[dict[str, Any]]:
    """Return configured RTMP multistream relays with live zombie-checked running state (read-only)."""
    relays = _load_relays(relays_file=relays_file)
    out: list[dict[str, Any]] = []
    for name, cfg in sorted(relays.items()):
        pid = cfg.get("pid")
        running = _pid_alive(pid, expected_comm="ffmpeg")
        out.append(
            {
                "name": name,
                "stream": str(cfg.get("stream", "cam1")),
                "url_masked": _mask_rtmp_url(str(cfg.get("url", ""))),
                "audio_copy": bool(cfg.get("audio_copy", False)),
                "running": running,
                "pid": int(pid) if (running and isinstance(pid, int)) else None,
            }
        )
    return out


def _build_relay_ffmpeg_cmd(
    ffmpeg_bin: str,
    stream: str,
    rtmp_url: str,
    audio_copy: bool = False,
) -> list[str]:
    """Build FFmpeg command to push a local MediaMTX stream to an RTMP destination."""
    audio_args = ["-c:a", "copy"] if audio_copy else ["-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    return [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-rtsp_transport",
        "tcp",
        "-timeout",
        "5000000",
        "-i",
        f"rtsp://127.0.0.1:8554/{stream}",
        "-c:v",
        "copy",
        *audio_args,
        "-flvflags",
        "no_duration_filesize",
        "-f",
        "flv",
        rtmp_url,
    ]


def hub_relay_add(
    name: str,
    stream: str,
    url: str,
    audio_copy: bool = False,
    relays_file: Path | None = None,
) -> int:
    """Save an RTMP multistream destination (YouTube, Twitch, Cloudflare, etc.)."""
    try:
        clean_name = _validate_stream_name(name)
        clean_stream = _validate_stream_name(stream)
        clean_url = _validate_media_url(url, ALLOWED_RELAY_SCHEMES)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    relays = _load_relays(relays_file=relays_file)
    prev = relays.get(clean_name) or {}
    old_pid = prev.get("pid")

    # If updating target URL or source stream of an active relay, stop the old process cleanly
    if _pid_alive(old_pid, expected_comm="ffmpeg") and (
        prev.get("url") != clean_url or prev.get("stream") != clean_stream
    ):
        with contextlib.suppress(OSError):
            os.kill(int(old_pid), signal.SIGTERM)
        reap_children()
        old_pid = None

    relays[clean_name] = {
        "stream": clean_stream,
        "url": clean_url,
        "audio_copy": bool(audio_copy),
        "pid": old_pid if _pid_alive(old_pid, expected_comm="ffmpeg") else None,
    }
    _save_relays(relays, relays_file=relays_file)
    print(f"RTMP relay '{clean_name}' saved:")
    print(f"  Source stream: {clean_stream} (rtsp://127.0.0.1:8554/{clean_stream})")
    print(f"  Destination:   {_mask_rtmp_url(clean_url)}")
    print(f"  Start it with: trilby hub relay start {clean_name}")
    return 0


def hub_relay_start(name: str, relays_file: Path | None = None) -> int:
    """Start pushing a saved RTMP relay via detached `ffmpeg -c:v copy`."""
    try:
        clean_name = _validate_stream_name(name)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    relays = _load_relays(relays_file=relays_file)
    cfg = relays.get(clean_name)
    if not cfg:
        print(f"ERROR: Relay '{clean_name}' not found. Add it with `trilby hub relay add`.", file=sys.stderr)
        return 1

    if _pid_alive(cfg.get("pid"), expected_comm="ffmpeg"):
        print(f"RTMP relay '{clean_name}' is already streaming (PID {cfg['pid']}).")
        return 0

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        print("ERROR: 'ffmpeg' is not installed.", file=sys.stderr)
        return 1

    log_file = RELAYS_LOG_DIR / f"{clean_name}.log"
    cmd = _build_relay_ffmpeg_cmd(
        ffmpeg_bin,
        str(cfg["stream"]),
        str(cfg["url"]),
        audio_copy=bool(cfg.get("audio_copy", False)),
    )
    with open_private_log(log_file) as lf:
        proc = subprocess.Popen(
            cmd,
            stdout=lf,
            stderr=lf,
            start_new_session=True,
        )

    time.sleep(0.45)
    if proc.poll() is not None:
        reap_children()
        print(
            f"ERROR: Relay '{clean_name}' exited immediately (code {proc.returncode}). "
            f"Check that stream '{cfg['stream']}' is LIVE and see log: {log_file}",
            file=sys.stderr,
        )
        return 1

    cfg["pid"] = proc.pid
    _save_relays(relays, relays_file=relays_file)
    print(f"RTMP relay '{clean_name}' STREAMING (PID {proc.pid}) -> {_mask_rtmp_url(str(cfg['url']))}")
    return 0


def hub_relay_stop(name: str, relays_file: Path | None = None) -> int:
    """Stop a running RTMP relay cleanly and reap child process."""
    try:
        clean_name = _validate_stream_name(name)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    relays = _load_relays(relays_file=relays_file)
    cfg = relays.get(clean_name)
    if not cfg:
        print(f"ERROR: Relay '{clean_name}' not found.", file=sys.stderr)
        return 1

    pid = cfg.get("pid")
    if _pid_alive(pid, expected_comm="ffmpeg"):
        try:
            os.kill(int(pid), signal.SIGTERM)
            print(f"Stopped RTMP relay '{clean_name}' (PID {pid}).")
        except OSError as exc:
            print(f"ERROR stopping relay '{clean_name}': {exc}", file=sys.stderr)
            return 1
        time.sleep(0.1)
        reap_children()
    else:
        print(f"RTMP relay '{clean_name}' was already stopped.")

    cfg["pid"] = None
    _save_relays(relays, relays_file=relays_file)
    return 0


def hub_relay_remove(name: str, relays_file: Path | None = None) -> int:
    """Stop (if running) and delete a saved RTMP relay."""
    try:
        clean_name = _validate_stream_name(name)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    relays = _load_relays(relays_file=relays_file)
    cfg = relays.get(clean_name)
    if not cfg:
        print(f"Relay '{clean_name}' was not configured.", file=sys.stderr)
        return 1

    pid = cfg.get("pid")
    if _pid_alive(pid, expected_comm="ffmpeg"):
        with contextlib.suppress(OSError):
            os.kill(int(pid), signal.SIGTERM)
        time.sleep(0.05)
        reap_children()

    del relays[clean_name]
    _save_relays(relays, relays_file=relays_file)
    print(f"RTMP relay '{clean_name}' removed.")
    return 0


def hub_relay_list(as_json: bool = False, relays_file: Path | None = None) -> int:
    """List configured RTMP multistream destinations."""
    items = get_relays_data(relays_file=relays_file)
    if as_json:
        print(json.dumps(items, indent=2, ensure_ascii=False))
        return 0
    if not items:
        print("No RTMP multistream relays configured yet.")
        print('Add one with: trilby hub relay add youtube cam1 "rtmp://a.rtmp.youtube.com/live2/YOUR_KEY"')
        return 0
    print(f"Configured RTMP relays ({len(items)}):")
    for r in items:
        state = f"STREAMING (PID {r['pid']})" if r["running"] else "STOPPED"
        print(f"  - {r['name']} [{state}] | stream={r['stream']} -> {r['url_masked']}")
    return 0
