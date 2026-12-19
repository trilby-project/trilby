"""Trilby Hub — Portable broadcast ingest & studio controller over MediaMTX.

Architecture:
  - Runtime adapter: launches MediaMTX via rootless Podman (Fedora/Rocky/Linux)
    or native binary (Linux / FreeBSD) using the same `mediamtx.yml`.
  - Controller & Web UI: pure Python 3 stdlib talking exclusively to MediaMTX's
    HTTP REST API (http://127.0.0.1:9997/v3/...) — zero external dependencies
    and 100% portable across Linux and FreeBSD.
"""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import re
import signal
import shutil
import socket
import subprocess
import sys
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from trilby import __version__

CONFIG_DIR = Path(
    os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")
) / "trilby" / "hub"
MEDIAMTX_YML = CONFIG_DIR / "mediamtx.yml"
PID_FILE = CONFIG_DIR / "mediamtx.pid"
STATE_FILE = CONFIG_DIR / "state.json"
CAMERAS_FILE = CONFIG_DIR / "cameras.json"
RELAYS_FILE = CONFIG_DIR / "relays.json"
RELAYS_LOG_DIR = CONFIG_DIR / "relays"

CONTAINER_NAME = "trilby-hub-mediamtx"
MEDIAMTX_IMAGE = "docker.io/bluenviron/mediamtx:latest"
DEFAULT_API_BASE = "http://127.0.0.1:9997"

_ALLOWED_SOURCE_SCHEMES = ("rtsp://", "rtsps://", "rtmp://", "rtmps://", "srt://", "http://", "https://")
_ALLOWED_RELAY_SCHEMES = ("rtmp://", "rtmps://")
_STREAM_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_/-]{0,63}$")
_DURATION_RE = re.compile(r"^(\d+)([smhd])$")


def _normalize_duration(value: str) -> str:
    """Normalize human durations (e.g. '7d' -> '168h') for MediaMTX/Go time.ParseDuration."""
    raw = str(value or "0s").strip().lower()
    if raw in {"0", "0s", "none", "forever"}:
        return "0s"
    m = _DURATION_RE.match(raw)
    if not m:
        raise ValueError(
            f"Invalid duration '{value}'. Use values like '0s', '30m', '24h', or '7d'."
        )
    amount = int(m.group(1))
    unit = m.group(2)
    if unit == "d":
        return f"{amount * 24}h"
    return f"{amount}{unit}"


def _validate_stream_name(name: str) -> str:
    cleaned = name.strip().strip("/")
    if not cleaned or cleaned == "all_others" or ".." in cleaned or not _STREAM_NAME_RE.match(cleaned):
        raise ValueError(
            f"Invalid stream/camera name '{name}'. Use letters, digits, '_', '-' (e.g. 'cam_patio')."
        )
    return cleaned


def _mask_url_credentials(url: str) -> str:
    """Mask password in rtsp://user:pass@host/... for safe display."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.password is None:
        return url
    user = parsed.username or ""
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = f":{parsed.port}" if parsed.port else ""
    netloc = f"{user}:***@{host}{port}" if user else f"***@{host}{port}"
    return urllib.parse.urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


def _load_cameras(cameras_file: Path | None = None) -> dict[str, dict[str, Any]]:
    path = cameras_file or CAMERAS_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _save_cameras(cameras: dict[str, dict[str, Any]], cameras_file: Path | None = None) -> None:
    path = cameras_file or CAMERAS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cameras, indent=2, ensure_ascii=False), encoding="utf-8")


def _mask_rtmp_url(url: str) -> str:
    """Mask stream key in rtmp://host/app/SECRET_KEY -> rtmp://host/app/***KEY."""
    masked = _mask_url_credentials(url)
    parsed = urllib.parse.urlsplit(masked)
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) >= 2:
        key = parts[-1]
        parts[-1] = f"***{key[-4:]}" if len(key) > 6 else "***"
        new_path = "/" + "/".join(parts)
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, new_path, "", ""))
    return masked


def _pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _load_relays(relays_file: Path | None = None) -> dict[str, dict[str, Any]]:
    path = relays_file or RELAYS_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _save_relays(relays: dict[str, dict[str, Any]], relays_file: Path | None = None) -> None:
    path = relays_file or RELAYS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(relays, indent=2, ensure_ascii=False), encoding="utf-8")


def _default_recordings_dir() -> Path:
    for candidate in ("Vídeos", "Videos"):
        p = Path.home() / candidate
        if p.is_dir():
            return p / "TrilbyHub"
    return Path.home() / "TrilbyHub"


def _render_mediamtx_yml(
    record_base: str,
    segment_duration: str = "10m",
    default_retention: str = "0s",
    cameras: dict[str, dict[str, Any]] | None = None,
) -> str:
    norm_seg = _normalize_duration(segment_duration)
    norm_ret = _normalize_duration(default_retention)

    lines = [
        "# Managed by Trilby Hub (`trilby hub up`)",
        "logLevel: info",
        "",
        "# REST API bound to localhost only for security",
        "api: yes",
        "apiAddress: 127.0.0.1:9997",
        "",
        "# Core low-latency broadcast protocols",
        "rtsp: yes",
        "rtspAddress: :8554",
        "rtmp: yes",
        "rtmpAddress: :1935",
        "srt: yes",
        "srtAddress: :8890",
        "webrtc: yes",
        "webrtcAddress: :8889",
        "webrtcLocalUDPAddress: :8189",
        "webrtcLocalTCPAddress: :8189",
        "hls: yes",
        "hlsAddress: :8888",
        "hlsVariant: lowLatency",
        "",
        "pathDefaults:",
        "  record: no",
        "  recordFormat: fmp4",
        "  recordPartDuration: 1s",
        f"  recordSegmentDuration: {norm_seg}",
        f"  recordDeleteAfter: {norm_ret}",
        f"  recordPath: {record_base}/%path/%Y-%m-%d_%H-%M-%S",
        "",
        "paths:",
    ]

    for cam_name, cfg in sorted((cameras or {}).items()):
        source = str(cfg.get("source", "")).strip()
        if not source:
            continue
        record = bool(cfg.get("record", False))
        # Continuous recording requires pulling continuously (sourceOnDemand: no)
        on_demand = False if record else bool(cfg.get("on_demand", True))
        retention = _normalize_duration(str(cfg.get("retention", "0s")))
        escaped_src = source.replace('"', '\\"')
        lines.extend([
            f"  {cam_name}:",
            f'    source: "{escaped_src}"',
            f"    sourceOnDemand: {'yes' if on_demand else 'no'}",
            f"    record: {'yes' if record else 'no'}",
            f"    recordDeleteAfter: {retention}",
        ])

    lines.append("  all_others:")
    return "\n".join(lines) + "\n"


def _api_request(
    method: str,
    endpoint: str,
    body: dict[str, Any] | None = None,
    api_base: str = DEFAULT_API_BASE,
    timeout: float = 3.0,
) -> tuple[int, Any]:
    url = f"{api_base.rstrip('/')}{endpoint}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace").strip()
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace").strip()
        try:
            parsed = json.loads(raw) if raw else {"error": str(exc)}
        except json.JSONDecodeError:
            parsed = {"error": raw or str(exc)}
        return exc.code, parsed
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, {"error": str(exc)}


def _detect_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _detect_tailscale_ip() -> str | None:
    ts = shutil.which("tailscale")
    if not ts:
        return None
    try:
        res = subprocess.run([ts, "ip", "-4"], capture_output=True, text=True, timeout=2.0, check=False)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip().splitlines()[0]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def _select_runtime(requested: str) -> str:
    if requested in {"podman", "native"}:
        return requested
    if platform.system().lower() == "linux" and shutil.which("podman"):
        return "podman"
    if shutil.which("mediamtx"):
        return "native"
    if shutil.which("podman"):
        return "podman"
    return "none"


def hub_up(
    runtime: str = "auto",
    recordings_dir: str | None = None,
    segment_duration: str = "10m",
    retention: str = "0s",
) -> int:
    """Generate mediamtx.yml and start MediaMTX via Podman (rootless) or native binary."""
    chosen = _select_runtime(runtime)
    if chosen == "none":
        print(
            "ERROR: Neither 'podman' nor native 'mediamtx' binary was found.\n"
            "On Fedora/Rocky install Podman: sudo dnf install podman\n"
            "On FreeBSD/Linux install native MediaMTX: https://github.com/bluenviron/mediamtx/releases",
            file=sys.stderr,
        )
        return 1

    try:
        norm_seg = _normalize_duration(segment_duration)
        norm_ret = _normalize_duration(retention)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    rec_dir = Path(recordings_dir).expanduser().resolve() if recordings_dir else _default_recordings_dir()
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    rec_dir.mkdir(parents=True, exist_ok=True)

    # Check if already responding
    code, _ = _api_request("GET", "/v3/config/global/get", timeout=1.0)
    if code == 200:
        print("Trilby Hub (MediaMTX) is already running on 127.0.0.1:9997.")
        return 0

    cameras = _load_cameras()
    record_base = "/recordings" if chosen == "podman" else str(rec_dir)
    MEDIAMTX_YML.write_text(
        _render_mediamtx_yml(record_base, norm_seg, norm_ret, cameras=cameras),
        encoding="utf-8",
    )
    STATE_FILE.write_text(
        json.dumps(
            {
                "runtime": chosen,
                "recordings_dir": str(rec_dir),
                "segment_duration": norm_seg,
                "retention": norm_ret,
                "config_file": str(MEDIAMTX_YML),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    if chosen == "podman":
        podman = shutil.which("podman")
        if not podman:
            print("ERROR: 'podman' not found.", file=sys.stderr)
            return 1
        # Remove any stopped container with the same name
        subprocess.run([podman, "rm", "-f", CONTAINER_NAME], capture_output=True, check=False)
        print(f"==> Starting MediaMTX via rootless Podman ({MEDIAMTX_IMAGE})...")
        cmd = [
            podman,
            "run",
            "-d",
            "--name",
            CONTAINER_NAME,
            "--network=host",
            "--security-opt",
            "label=disable",
            "-v",
            f"{MEDIAMTX_YML}:/mediamtx.yml:ro",
            "-v",
            f"{rec_dir}:/recordings:rw",
            MEDIAMTX_IMAGE,
            "/mediamtx.yml",
        ]
        res = subprocess.run(cmd, check=False)
        if res.returncode != 0:
            return res.returncode
    else:
        mtx = shutil.which("mediamtx")
        if not mtx:
            print("ERROR: native 'mediamtx' binary not found in PATH.", file=sys.stderr)
            return 1
        log_file = CONFIG_DIR / "mediamtx.log"
        print(f"==> Starting native MediaMTX ({mtx})...")
        with open(log_file, "ab") as lf:
            proc = subprocess.Popen(
                [mtx, str(MEDIAMTX_YML)],
                stdout=lf,
                stderr=lf,
                start_new_session=True,
            )
        PID_FILE.write_text(str(proc.pid), encoding="utf-8")

    # Wait briefly for API readiness
    for _ in range(15):
        c, _ = _api_request("GET", "/v3/config/global/get", timeout=1.0)
        if c == 200:
            print(f"Trilby Hub is ONLINE ({chosen}).")
            print(f"  Recordings (fMP4, {segment_duration} segments): {rec_dir}")
            print("  Next: run `trilby hub urls cam1` or `trilby hub ui`")
            return 0
        time.sleep(0.3)

    print(
        "WARN: MediaMTX started, but API 127.0.0.1:9997 did not respond within 4.5s.\n"
        f"Check logs ({'podman logs ' + CONTAINER_NAME if chosen == 'podman' else str(CONFIG_DIR / 'mediamtx.log')}).",
        file=sys.stderr,
    )
    return 1


def hub_stop() -> int:
    """Stop MediaMTX cleanly (Podman container and/or native PID)."""
    stopped = False

    if shutil.which("podman"):
        res = subprocess.run(
            ["podman", "rm", "-f", CONTAINER_NAME],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            print(f"Stopped Podman container '{CONTAINER_NAME}'.")
            stopped = True

    if PID_FILE.is_file():
        try:
            pid = int(PID_FILE.read_text(encoding="utf-8").strip())
            os.kill(pid, signal.SIGTERM)
            print(f"Sent SIGTERM to native MediaMTX (PID {pid}).")
            stopped = True
        except (ValueError, ProcessLookupError, PermissionError):
            pass
        PID_FILE.unlink(missing_ok=True)

    if not stopped:
        print("Trilby Hub was not running.")

    # Also stop any running RTMP relay processes cleanly
    relays = _load_relays()
    changed = False
    for rname, rcfg in relays.items():
        rpid = rcfg.get("pid")
        if _pid_alive(rpid):
            try:
                os.kill(int(rpid), signal.SIGTERM)
                print(f"Stopped RTMP relay '{rname}' (PID {rpid}).")
            except OSError:
                pass
            rcfg["pid"] = None
            changed = True
    if changed:
        _save_relays(relays)
    return 0


def _get_segment_duration_str() -> str:
    if STATE_FILE.is_file():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if data.get("segment_duration"):
                return str(data["segment_duration"])
        except (OSError, json.JSONDecodeError):
            pass
    return "10m"


def hub_set_segment(segment_duration: str, api_base: str = DEFAULT_API_BASE) -> int:
    """Update fMP4 recording segment duration (e.g. 10m, 15m, 30m, 1h) live and persistently."""
    try:
        norm = _normalize_duration(segment_duration)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if norm == "0s":
        print("ERROR: Segment duration must be > 0 (e.g. 10m, 15m, 30m, 1h).", file=sys.stderr)
        return 1

    # Persist in STATE_FILE so next `hub up` uses it too
    state: dict[str, Any] = {}
    if STATE_FILE.is_file():
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            state = {}
    state["segment_duration"] = norm
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")

    # Apply live to MediaMTX pathDefaults if online
    code, resp = _api_request(
        "PATCH",
        "/v3/config/pathdefaults/patch",
        {"recordSegmentDuration": norm},
        api_base=api_base,
    )
    if code in (200, 201):
        print(f"fMP4 recording block size updated live to: {norm}")
        return 0
    if code == 0:
        print(f"fMP4 recording block size saved as: {norm} (applies on next `trilby hub up`).")
        return 0
    print(f"WARN: Saved {norm}, but MediaMTX API returned HTTP {code}: {resp}", file=sys.stderr)
    return 1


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

    # Fetch path configs to know which paths have record enabled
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
        "cameras": get_cameras_data(api_base=api_base, live_paths=live_map),
        "relays": get_relays_data(),
        "segment_duration": _get_segment_duration_str(),
        "lan_ip": _detect_lan_ip(),
        "tailscale_ip": _detect_tailscale_ip(),
        "recordings_dir": _get_recordings_dir_str(),
    }


def get_relays_data(relays_file: Path | None = None) -> list[dict[str, Any]]:
    """Return all configured RTMP multistream relays with live running state."""
    relays = _load_relays(relays_file=relays_file)
    out: list[dict[str, Any]] = []
    dirty = False
    for name, cfg in sorted(relays.items()):
        pid = cfg.get("pid")
        running = _pid_alive(pid)
        if pid and not running:
            cfg["pid"] = None
            dirty = True
        out.append(
            {
                "name": name,
                "stream": str(cfg.get("stream", "cam1")),
                "url_masked": _mask_rtmp_url(str(cfg.get("url", ""))),
                "audio_copy": bool(cfg.get("audio_copy", False)),
                "running": running,
                "pid": int(pid) if running else None,
            }
        )
    if dirty:
        _save_relays(relays, relays_file=relays_file)
    return out


def _build_relay_ffmpeg_cmd(
    ffmpeg_bin: str,
    stream: str,
    rtmp_url: str,
    audio_copy: bool = False,
) -> list[str]:
    """Build FFmpeg command to push a local MediaMTX stream to an RTMP destination.

    Video is always copied (`-c:v copy`, ~0% CPU). Audio defaults to AAC 160k so
    RTMP/FLV works seamlessly even when OBS publishes Opus for WebRTC preview.
    """
    audio_args = ["-c:a", "copy"] if audio_copy else ["-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    return [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-rtsp_transport",
        "tcp",
        "-i",
        f"rtsp://127.0.0.1:8554/{stream}",
        "-c:v",
        "copy",
        *audio_args,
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
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    clean_url = url.strip()
    if not clean_url.lower().startswith(_ALLOWED_RELAY_SCHEMES):
        print(
            f"ERROR: Relay URL must start with rtmp:// or rtmps:// (got '{url}').",
            file=sys.stderr,
        )
        return 1

    relays = _load_relays(relays_file=relays_file)
    old_pid = relays.get(clean_name, {}).get("pid")
    relays[clean_name] = {
        "stream": clean_stream,
        "url": clean_url,
        "audio_copy": bool(audio_copy),
        "pid": old_pid if _pid_alive(old_pid) else None,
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

    if _pid_alive(cfg.get("pid")):
        print(f"RTMP relay '{clean_name}' is already streaming (PID {cfg['pid']}).")
        return 0

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        print("ERROR: 'ffmpeg' is not installed.", file=sys.stderr)
        return 1

    RELAYS_LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = RELAYS_LOG_DIR / f"{clean_name}.log"
    cmd = _build_relay_ffmpeg_cmd(
        ffmpeg_bin,
        str(cfg["stream"]),
        str(cfg["url"]),
        audio_copy=bool(cfg.get("audio_copy", False)),
    )
    with open(log_file, "ab") as lf:
        proc = subprocess.Popen(
            cmd,
            stdout=lf,
            stderr=lf,
            start_new_session=True,
        )

    # Brief check to catch immediate connection errors
    time.sleep(0.4)
    if proc.poll() is not None:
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
    """Stop a running RTMP relay cleanly."""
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
    if _pid_alive(pid):
        try:
            os.kill(int(pid), signal.SIGTERM)
            print(f"Stopped RTMP relay '{clean_name}' (PID {pid}).")
        except OSError as exc:
            print(f"ERROR stopping relay '{clean_name}': {exc}", file=sys.stderr)
            return 1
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
    if _pid_alive(pid):
        try:
            os.kill(int(pid), signal.SIGTERM)
        except OSError:
            pass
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
        print("Add one with: trilby hub relay add youtube cam1 \"rtmp://a.rtmp.youtube.com/live2/YOUR_KEY\"")
        return 0
    print(f"Configured RTMP relays ({len(items)}):")
    for r in items:
        state = f"STREAMING (PID {r['pid']})" if r["running"] else "STOPPED"
        print(f"  - {r['name']} [{state}] | stream={r['stream']} -> {r['url_masked']}")
    return 0


def get_cameras_data(
    api_base: str = DEFAULT_API_BASE,
    live_paths: dict[str, dict[str, Any]] | None = None,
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
        out.append(
            {
                "name": name,
                "source_masked": _mask_url_credentials(str(cfg.get("source", ""))),
                "retention": str(cfg.get("retention", "0s")),
                "record": bool(cfg.get("record", False)),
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
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    clean_src = source.strip()
    if not clean_src.lower().startswith(_ALLOWED_SOURCE_SCHEMES):
        print(
            f"ERROR: Unsupported source URL '{source}'. "
            f"Must start with one of: {', '.join(_ALLOWED_SOURCE_SCHEMES)}",
            file=sys.stderr,
        )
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

    # Hot-apply to MediaMTX if currently online
    safe_name = urllib.parse.quote(clean_name, safe="")
    payload = {
        "source": clean_src,
        "sourceOnDemand": effective_on_demand,
        "record": bool(record),
        "recordDeleteAfter": norm_ret,
    }
    code, resp = _api_request("POST", f"/v3/config/paths/add/{safe_name}", payload, api_base=api_base)
    if code == 400:
        # Path already exists in MediaMTX config; patch it in place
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


def _get_recordings_dir_str() -> str:
    if STATE_FILE.is_file():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if data.get("recordings_dir"):
                return str(data["recordings_dir"])
        except (OSError, json.JSONDecodeError):
            pass
    return str(_default_recordings_dir())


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
    print(f"  Recordings:   {data['recordings_dir']}")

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


def hub_record(path_name: str, state: str) -> int:
    """Toggle native fMP4 recording on a MediaMTX path via REST API :9997."""
    enabled = state.lower() in {"on", "true", "1", "start"}
    safe_name = urllib.parse.quote(path_name, safe="")
    payload = {"record": enabled}

    # Try patching an existing path config first; if 404, add it dynamically.
    code, resp = _api_request("PATCH", f"/v3/config/paths/patch/{safe_name}", payload)
    if code == 404:
        code, resp = _api_request("POST", f"/v3/config/paths/add/{safe_name}", payload)

    if code in (200, 201):
        status_str = "ON (fMP4)" if enabled else "OFF"
        print(f"Recording for '{path_name}': {status_str}")
        if enabled:
            print(f"  Output directory: {_get_recordings_dir_str()}/{path_name}/")
        return 0

    print(f"ERROR toggling recording for '{path_name}' (HTTP {code}): {resp}", file=sys.stderr)
    return 1


def build_stream_urls(stream_name: str = "cam1") -> dict[str, Any]:
    lan_ip = _detect_lan_ip()
    ts_ip = _detect_tailscale_ip()

    def _for_host(host: str) -> dict[str, str]:
        return {
            "srt_publish": f"srt://{host}:8890?streamid=publish:{stream_name}&pkt_size=1316",
            "srt_read": f"srt://{host}:8890?streamid=read:{stream_name}",
            "rtsp_read": f"rtsp://{host}:8554/{stream_name}",
            "rtmp_publish": f"rtmp://{host}:1935/{stream_name}",
            "webrtc_preview": f"http://{host}:8889/{stream_name}",
            "webrtc_publish": f"http://{host}:8889/{stream_name}/publish",
        }

    result: dict[str, Any] = {
        "stream": stream_name,
        "lan_ip": lan_ip,
        "lan": _for_host(lan_ip),
        "obs_local_rtsp": f"rtsp://127.0.0.1:8554/{stream_name}",
    }
    if ts_ip:
        result["tailscale_ip"] = ts_ip
        result["tailscale"] = _for_host(ts_ip)
    return result


def hub_urls(stream_name: str = "cam1") -> int:
    u = build_stream_urls(stream_name)
    lan = u["lan"]
    print(f"Trilby Hub URLs for stream '{stream_name}' (LAN IP: {u['lan_ip']})")
    print("=" * 68)
    print(f"  SRT Publish (OBS / mobile):  {lan['srt_publish']}")
    print(f"  RTMP Publish:                {lan['rtmp_publish']}")
    print(f"  OBS Local Read (RTSP):       {u['obs_local_rtsp']}")
    print(f"  OBS Network Read (SRT):      {lan['srt_read']}")
    print(f"  WebRTC Browser Preview:      {lan['webrtc_preview']}")
    print(f"  WebRTC Browser Publish*:     {lan['webrtc_publish']}")
    print("  (*Mobile browsers require HTTPS for camera/mic over LAN, e.g. via Tailscale cert)")
    if "tailscale" in u:
        ts = u["tailscale"]
        print(f"\nTailscale ({u['tailscale_ip']}):")
        print(f"  SRT Publish (remote):        {ts['srt_publish']}")
        print(f"  WebRTC Preview (remote):     {ts['webrtc_preview']}")
    return 0


_UI_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Trilby Hub — Broadcast Studio & Multiview</title>
<style>
  :root {
    --bg: #0f1117; --card: #181b24; --border: #272c3a;
    --text: #e8ecf4; --muted: #8b94a8; --accent: #6366f1;
    --ok: #22c55e; --rec: #ef4444; --warn: #f59e0b;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); padding: 20px; max-width: 1280px; margin: 0 auto; }
  header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 18px; border-bottom: 1px solid var(--border); padding-bottom: 14px; gap: 12px; flex-wrap: wrap; }
  h1 { font-size: 1.35rem; font-weight: 700; letter-spacing: -0.02em; }
  .header-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .tabs { display: flex; gap: 8px; margin-bottom: 18px; border-bottom: 1px solid var(--border); padding-bottom: 10px; flex-wrap: wrap; }
  .tab-btn { background: transparent; border: 1px solid var(--border); color: var(--muted); padding: 8px 14px; border-radius: 8px; font-size: 0.86rem; font-weight: 600; cursor: pointer; }
  .tab-btn.active { background: var(--accent); border-color: var(--accent); color: #fff; }
  .tab-panel { display: none; }
  .tab-panel.active { display: grid; grid-template-columns: 1fr; gap: 18px; }
  .badge { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; background: #222634; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); }
  .dot.on { background: var(--ok); box-shadow: 0 0 8px var(--ok); }
  .dot.rec { background: var(--rec); box-shadow: 0 0 8px var(--rec); }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 18px; }
  .card h2 { font-size: 0.92rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-bottom: 14px; display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
  table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
  th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); }
  th { color: var(--muted); font-weight: 600; font-size: 0.76rem; text-transform: uppercase; }
  button { cursor: pointer; border: 1px solid var(--border); background: #232838; color: var(--text); padding: 6px 12px; border-radius: 6px; font-size: 0.82rem; font-weight: 600; }
  button:hover { background: #2d3448; }
  button.rec-on { background: var(--rec); border-color: var(--rec); color: #fff; }
  button.ok-btn { background: #15803d; border-color: #15803d; color: #fff; }
  button.danger { border-color: #7f1d1d; color: #fca5a5; }
  button.danger:hover { background: #7f1d1d; color: #fff; }
  button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
  .url-row { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
  .url-label { width: 175px; font-size: 0.82rem; color: var(--muted); flex-shrink: 0; }
  .url-val { flex: 1; font-family: ui-monospace, monospace; font-size: 0.82rem; background: #10131a; border: 1px solid var(--border); padding: 6px 10px; border-radius: 6px; overflow-x: auto; white-space: nowrap; }
  input[type=text], select { background: #10131a; border: 1px solid var(--border); color: var(--text); padding: 7px 10px; border-radius: 6px; font-size: 0.86rem; }
  .form-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: flex-end; margin-bottom: 12px; }
  .field { display: flex; flex-direction: column; gap: 4px; }
  .field label { font-size: 0.76rem; color: var(--muted); }
  .chk { display: inline-flex; align-items: center; gap: 6px; font-size: 0.84rem; color: var(--text); padding: 6px 4px; }
  .meta { font-size: 0.82rem; color: var(--muted); margin-top: 6px; }
  .empty { color: var(--muted); font-size: 0.9rem; padding: 12px 0; }
  .msg { font-size: 0.84rem; margin-top: 8px; min-height: 1.2em; }
  .msg.ok { color: var(--ok); }
  .msg.err { color: #f87171; }
  .mv-toolbar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .mv-grid { display: grid; gap: 12px; grid-template-columns: repeat(2, 1fr); }
  .mv-grid.cols-1 { grid-template-columns: 1fr; }
  .mv-grid.cols-2 { grid-template-columns: repeat(2, 1fr); }
  .mv-grid.cols-3 { grid-template-columns: repeat(3, 1fr); }
  @media (max-width: 820px) { .mv-grid.cols-2, .mv-grid.cols-3 { grid-template-columns: 1fr; } }
  .mv-tile { background: #0a0c10; border: 1px solid var(--border); border-radius: 8px; overflow: hidden; display: flex; flex-direction: column; }
  .mv-bar { display: flex; justify-content: space-between; align-items: center; padding: 7px 10px; background: #141822; border-bottom: 1px solid var(--border); font-size: 0.82rem; gap: 8px; }
  .mv-frame-wrap { position: relative; width: 100%; aspect-ratio: 16 / 9; background: #000; }
  .mv-frame-wrap iframe { position: absolute; inset: 0; width: 100%; height: 100%; border: 0; }
</style>
</head>
<body>
  <header>
    <div>
      <h1>Trilby Hub</h1>
      <div class="meta" id="metaLine">Connecting to MediaMTX REST API...</div>
    </div>
    <div class="header-right">
      <button class="ok-btn" onclick="hubControl('up')">Start Hub</button>
      <button class="danger" onclick="hubControl('stop')">Stop Hub</button>
      <div class="badge"><span class="dot" id="hubDot"></span><span id="hubState">Checking</span></div>
    </div>
  </header>

  <div id="globalMsg" class="msg" style="margin-bottom:10px;"></div>

  <nav class="tabs">
    <button class="tab-btn active" data-tab="studio" onclick="switchTab('studio')">Studio & Streams</button>
    <button class="tab-btn" data-tab="relays" onclick="switchTab('relays')">Multistream (RTMP)</button>
    <button class="tab-btn" data-tab="cameras" onclick="switchTab('cameras')">IP Cameras</button>
    <button class="tab-btn" data-tab="multiview" onclick="switchTab('multiview')">Multiview Mosaic</button>
  </nav>

  <!-- TAB 1: STUDIO & STREAMS -->
  <div id="tab-studio" class="tab-panel active">
    <section class="card">
      <h2>
        <span>Live Streams & Native fMP4 Recording</span>
        <span class="mv-toolbar">
          <label for="segSelect" style="font-size:0.78rem;color:var(--muted);">fMP4 block:</label>
          <select id="segSelect" onchange="setSegment(this.value)">
            <option value="5m">5 min</option>
            <option value="10m" selected>10 min</option>
            <option value="15m">15 min</option>
            <option value="30m">30 min</option>
            <option value="1h">1 hour</option>
          </select>
        </span>
      </h2>
      <div id="streamsArea" class="empty">Loading...</div>
    </section>

    <section class="card">
      <h2>Quick Ingest & Studio URLs</h2>
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:14px;">
        <label for="camName" style="font-size:0.85rem;color:var(--muted);">Stream name:</label>
        <input id="camName" type="text" value="cam1" style="width:180px;" oninput="refreshUrls()" />
      </div>
      <div id="urlsArea"></div>
      <div class="meta" id="recDirLine"></div>
    </section>
  </div>

  <!-- TAB 2: MULTISTREAM (RTMP) -->
  <div id="tab-relays" class="tab-panel">
    <section class="card">
      <h2>Add RTMP Multistream Destination (YouTube · Twitch · Cloudflare · Kick)</h2>
      <div class="form-row">
        <div class="field">
          <label for="relName">Destination Name</label>
          <input id="relName" type="text" placeholder="youtube" style="width:150px;" />
        </div>
        <div class="field">
          <label for="relStream">Source Stream</label>
          <input id="relStream" type="text" value="cam1" style="width:130px;" />
        </div>
        <div class="field" style="flex:1;min-width:260px;">
          <label for="relUrl">RTMP Server URL + Stream Key</label>
          <input id="relUrl" type="text" placeholder="rtmp://a.rtmp.youtube.com/live2/xxxx-xxxx-xxxx" style="width:100%;" />
        </div>
        <button class="primary" onclick="addRelay()">Add Destination</button>
      </div>
      <div class="meta">Uses <code>ffmpeg -c:v copy</code> (~0% video CPU) + AAC audio so YouTube/Twitch/Cloudflare work even when OBS sends Opus for WebRTC preview.</div>
      <div id="relMsg" class="msg"></div>
    </section>

    <section class="card">
      <h2>Configured RTMP Destinations</h2>
      <div id="relaysArea" class="empty">No RTMP destinations configured yet.</div>
    </section>
  </div>

  <!-- TAB 2: IP CAMERAS -->
  <div id="tab-cameras" class="tab-panel">
    <section class="card">
      <h2>Add IP Camera / Pull Source (RTSP · SRT · RTMP)</h2>
      <div class="form-row">
        <div class="field">
          <label for="ipName">Camera Name</label>
          <input id="ipName" type="text" placeholder="cam_patio" style="width:160px;" />
        </div>
        <div class="field" style="flex:1;min-width:260px;">
          <label for="ipSource">Source URL (RTSP / SRT / RTMP / HTTP)</label>
          <input id="ipSource" type="text" placeholder="rtsp://user:pass@192.168.0.50:554/stream1" style="width:100%;" />
        </div>
        <div class="field">
          <label for="ipRetention">Disk Retention</label>
          <select id="ipRetention">
            <option value="0s">Keep forever (0s)</option>
            <option value="24h">24 hours</option>
            <option value="72h">3 days (72h)</option>
            <option value="7d" selected>7 days (168h)</option>
            <option value="30d">30 days (720h)</option>
          </select>
        </div>
      </div>
      <div class="form-row" style="align-items:center;">
        <label class="chk"><input id="ipRecord" type="checkbox" /> Record fMP4 continuously</label>
        <label class="chk"><input id="ipOnDemand" type="checkbox" checked /> Pull on-demand (save bandwidth when idle)</label>
        <button class="primary" onclick="addCamera()">Add Camera</button>
      </div>
      <div id="camMsg" class="msg"></div>
    </section>

    <section class="card">
      <h2>Configured IP Cameras</h2>
      <div id="camerasArea" class="empty">No IP cameras configured yet.</div>
    </section>
  </div>

  <!-- TAB 3: MULTIVIEW MOSAIC -->
  <div id="tab-multiview" class="tab-panel">
    <section class="card">
      <h2>
        <span>Live Multiview Mosaic</span>
        <span class="mv-toolbar">
          <label style="font-size:0.78rem;color:var(--muted);">Grid:</label>
          <select id="mvCols" onchange="renderMultiview(true)">
            <option value="1">1×1</option>
            <option value="2" selected>2×2</option>
            <option value="3">3×3</option>
          </select>
          <label style="font-size:0.78rem;color:var(--muted);">Protocol:</label>
          <select id="mvProto" onchange="renderMultiview(true)">
            <option value="webrtc" selected>WebRTC (~0.2s)</option>
            <option value="hls">LL-HLS (~2s)</option>
          </select>
          <button onclick="renderMultiview(true)">Reload Feeds</button>
        </span>
      </h2>
      <div id="multiviewArea" class="empty">No streams or cameras available yet.</div>
    </section>
  </div>

<script>
let lastStatus = null;
let currentTab = "studio";
let lastMvSignature = "";

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
}

function previewHost(data) {
  return (window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost")
    ? "127.0.0.1"
    : ((data && data.lan_ip) ? data.lan_ip : window.location.hostname);
}

function switchTab(name) {
  currentTab = name;
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab-panel").forEach(p => p.classList.toggle("active", p.id === `tab-${name}`));
  if (name === "multiview") {
    renderMultiview(false);
  }
}

function copyText(txt, btn) {
  navigator.clipboard.writeText(txt).then(() => {
    const old = btn.textContent;
    btn.textContent = "Copied";
    setTimeout(() => btn.textContent = old, 1200);
  });
}

async function hubControl(action) {
  const g = document.getElementById("globalMsg");
  g.className = "msg";
  g.textContent = action === "up" ? "Starting MediaMTX (Trilby Hub)..." : "Stopping Trilby Hub...";
  try {
    const res = await fetch("/api/hub/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action })
    });
    const out = await res.json();
    if (res.ok && out.ok) {
      g.className = "msg ok";
      g.textContent = action === "up" ? "Trilby Hub is ONLINE." : "Trilby Hub stopped.";
    } else {
      g.className = "msg err";
      g.textContent = out.error || "Command failed.";
    }
  } catch (e) {
    g.className = "msg err";
    g.textContent = String(e);
  }
  pollStatus();
}

async function setSegment(val) {
  const g = document.getElementById("globalMsg");
  g.className = "msg";
  g.textContent = `Updating fMP4 block size to ${val}...`;
  const res = await fetch("/api/segment", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ segment: val })
  });
  const out = await res.json();
  g.className = (res.ok && out.ok) ? "msg ok" : "msg err";
  g.textContent = (res.ok && out.ok) ? `fMP4 recording block size set to ${val}.` : (out.error || "Failed.");
}

async function addRelay() {
  const msg = document.getElementById("relMsg");
  const name = document.getElementById("relName").value.trim();
  const stream = document.getElementById("relStream").value.trim() || "cam1";
  const url = document.getElementById("relUrl").value.trim();
  if (!name || !url) {
    msg.className = "msg err";
    msg.textContent = "Please provide Destination Name and RTMP URL.";
    return;
  }
  const res = await fetch("/api/relays/add", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, stream, url })
  });
  const out = await res.json();
  if (res.ok && out.ok) {
    msg.className = "msg ok";
    msg.textContent = `Destination '${name}' saved. Click Start when stream '${stream}' is LIVE.`;
    document.getElementById("relName").value = "";
    document.getElementById("relUrl").value = "";
    pollStatus();
  } else {
    msg.className = "msg err";
    msg.textContent = out.error || "Invalid RTMP URL or name.";
  }
}

async function relayAction(action, name) {
  const msg = document.getElementById("relMsg");
  if (action === "remove" && !confirm(`Remove RTMP destination '${name}'?`)) return;
  msg.className = "msg";
  msg.textContent = `${action} '${name}'...`;
  const res = await fetch(`/api/relays/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name })
  });
  const out = await res.json();
  msg.className = (res.ok && out.ok) ? "msg ok" : "msg err";
  msg.textContent = (res.ok && out.ok) ? `Relay '${name}': ${action} OK.` : (out.error || `Failed to ${action} '${name}'.`);
  pollStatus();
}

function renderRelays(data) {
  const area = document.getElementById("relaysArea");
  const items = (data && data.relays) ? data.relays : [];
  if (!items.length) {
    area.innerHTML = `<div class="empty">No RTMP destinations configured yet. Add YouTube, Twitch, Cloudflare or Kick above.</div>`;
    return;
  }
  area.innerHTML = `<table>
    <thead><tr><th>Destination</th><th>State</th><th>Source Stream</th><th>RTMP Target</th><th>Actions</th></tr></thead>
    <tbody>
      ${items.map(r => {
        const btn = r.running
          ? `<button class="rec-on" onclick='relayAction("stop", ${JSON.stringify(r.name)})'>STOP</button>`
          : `<button class="ok-btn" onclick='relayAction("start", ${JSON.stringify(r.name)})'>START LIVE</button>`;
        return `<tr>
          <td><strong>${esc(r.name)}</strong></td>
          <td><span class="badge"><span class="dot ${r.running ? 'rec' : ''}"></span>${r.running ? 'STREAMING' : 'STOPPED'}</span></td>
          <td>${esc(r.stream)}</td>
          <td style="font-family:ui-monospace,monospace;font-size:0.8rem;">${esc(r.url_masked)}</td>
          <td style="display:flex;gap:6px;">
            ${btn}
            <button class="danger" onclick='relayAction("remove", ${JSON.stringify(r.name)})'>Remove</button>
          </td>
        </tr>`;
      }).join("")}
    </tbody>
  </table>`;
}

async function toggleRec(name, currentlyOn) {
  await fetch("/api/record", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: name, record: !currentlyOn })
  });
  pollStatus();
}

async function addCamera() {
  const msg = document.getElementById("camMsg");
  const name = document.getElementById("ipName").value.trim();
  const source = document.getElementById("ipSource").value.trim();
  const retention = document.getElementById("ipRetention").value;
  const record = document.getElementById("ipRecord").checked;
  const on_demand = document.getElementById("ipOnDemand").checked;
  if (!name || !source) {
    msg.className = "msg err";
    msg.textContent = "Please provide both Camera Name and Source URL.";
    return;
  }
  msg.className = "msg";
  msg.textContent = "Adding camera...";
  try {
    const res = await fetch("/api/cameras/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, source, retention, record, on_demand })
    });
    const out = await res.json();
    if (res.ok && out.ok) {
      msg.className = "msg ok";
      msg.textContent = `Camera '${name}' saved and hot-loaded.`;
      document.getElementById("ipName").value = "";
      document.getElementById("ipSource").value = "";
      pollStatus();
    } else {
      msg.className = "msg err";
      msg.textContent = out.error || "Failed to add camera.";
    }
  } catch (e) {
    msg.className = "msg err";
    msg.textContent = String(e);
  }
}

async function removeCamera(name) {
  if (!confirm(`Remove IP camera '${name}'?`)) return;
  await fetch("/api/cameras/remove", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name })
  });
  pollStatus();
}

function refreshUrls() {
  const cam = (document.getElementById("camName").value || "cam1").trim();
  const lan = (lastStatus && lastStatus.lan_ip) ? lastStatus.lan_ip : "127.0.0.1";
  const ts = lastStatus && lastStatus.tailscale_ip;
  const rows = [
    ["SRT Publish (OBS/App)", `srt://${lan}:8890?streamid=publish:${cam}&pkt_size=1316`],
    ["OBS Read (Local RTSP)", `rtsp://127.0.0.1:8554/${cam}`],
    ["OBS Read (LAN SRT)", `srt://${lan}:8890?streamid=read:${cam}`],
    ["WebRTC Preview", `http://${lan}:8889/${cam}`],
    ["WebRTC Publish (WHIP)", `http://${lan}:8889/${cam}/publish`],
  ];
  if (ts) {
    rows.push(["Tailscale SRT Publish", `srt://${ts}:8890?streamid=publish:${cam}&pkt_size=1316`]);
  }
  const el = document.getElementById("urlsArea");
  el.innerHTML = rows.map(([label, val]) => `
    <div class="url-row">
      <div class="url-label">${esc(label)}</div>
      <div class="url-val">${esc(val)}</div>
      <button onclick='copyText(${JSON.stringify(val)}, this)'>Copy</button>
    </div>
  `).join("");
}

function renderCameras(data) {
  const area = document.getElementById("camerasArea");
  const cams = (data && data.cameras) ? data.cameras : [];
  if (!cams.length) {
    area.innerHTML = `<div class="empty">No IP cameras configured yet. Add an RTSP/SRT camera above or via <code>trilby hub add</code>.</div>`;
    return;
  }
  const host = previewHost(data);
  area.innerHTML = `<table>
    <thead><tr><th>Camera</th><th>State</th><th>Source</th><th>Retention</th><th>Mode</th><th>Actions</th></tr></thead>
    <tbody>
      ${cams.map(c => {
        const webrtcUrl = `http://${host}:8889/${encodeURIComponent(c.name)}`;
        const hlsUrl = `http://${host}:8888/${encodeURIComponent(c.name)}`;
        const recBtn = c.record
          ? `<button class="rec-on" onclick='toggleRec(${JSON.stringify(c.name)}, true)'>STOP REC</button>`
          : `<button onclick='toggleRec(${JSON.stringify(c.name)}, false)'>REC</button>`;
        return `<tr>
          <td><strong>${esc(c.name)}</strong></td>
          <td><span class="badge"><span class="dot ${c.record ? 'rec' : (c.ready ? 'on' : '')}"></span>${c.record ? 'REC' : (c.ready ? 'LIVE' : 'IDLE')}</span></td>
          <td style="font-family:ui-monospace,monospace;font-size:0.8rem;">${esc(c.source_masked)}</td>
          <td>${esc(c.retention)}</td>
          <td>${c.on_demand ? 'On-demand' : 'Always-on'}</td>
          <td style="display:flex;gap:6px;flex-wrap:wrap;">
            ${recBtn}
            <button onclick="window.open('${webrtcUrl}','_blank')">WebRTC</button>
            <button onclick="window.open('${hlsUrl}','_blank')">HLS</button>
            <button class="danger" onclick='removeCamera(${JSON.stringify(c.name)})'>Remove</button>
          </td>
        </tr>`;
      }).join("")}
    </tbody>
  </table>`;
}

function renderMultiview(force) {
  const area = document.getElementById("multiviewArea");
  if (!lastStatus || !lastStatus.online) {
    lastMvSignature = "";
    area.className = "empty";
    area.innerHTML = "MediaMTX is offline. Start it with <code>trilby hub up</code>.";
    return;
  }
  const seen = new Map();
  (lastStatus.paths || []).forEach(p => seen.set(p.name, { name: p.name, ready: p.ready, recording: p.recording }));
  (lastStatus.cameras || []).forEach(c => {
    if (!seen.has(c.name)) seen.set(c.name, { name: c.name, ready: c.ready, recording: c.record });
  });
  const items = Array.from(seen.values());
  const cols = document.getElementById("mvCols").value;
  const proto = document.getElementById("mvProto").value;
  const sig = `${cols}|${proto}|` + items.map(i => i.name).join(",");

  if (!items.length) {
    lastMvSignature = "";
    area.className = "empty";
    area.innerHTML = "No active streams or configured IP cameras yet. Publish via OBS/SRT or add a camera in the <strong>IP Cameras</strong> tab.";
    return;
  }
  if (!force && sig === lastMvSignature) return;
  lastMvSignature = sig;

  const host = previewHost(lastStatus);
  const port = proto === "hls" ? 8888 : 8889;
  area.className = `mv-grid cols-${cols}`;
  area.innerHTML = items.map(item => {
    const src = `http://${host}:${port}/${encodeURIComponent(item.name)}`;
    return `<div class="mv-tile">
      <div class="mv-bar">
        <span><span class="dot ${item.recording ? 'rec' : (item.ready ? 'on' : '')}" style="display:inline-block;margin-right:6px;"></span><strong>${esc(item.name)}</strong></span>
        <span style="display:flex;gap:6px;">
          <button style="padding:3px 8px;font-size:0.74rem;" onclick="window.open('${src}','_blank')">Pop-out</button>
        </span>
      </div>
      <div class="mv-frame-wrap">
        <iframe src="${src}" allow="autoplay; fullscreen" allowfullscreen></iframe>
      </div>
    </div>`;
  }).join("");
}

async function pollStatus() {
  try {
    const res = await fetch("/api/status");
    const data = await res.json();
    lastStatus = data;

    const dot = document.getElementById("hubDot");
    const st = document.getElementById("hubState");
    const meta = document.getElementById("metaLine");
    const recLine = document.getElementById("recDirLine");

    if (data.online) {
      dot.className = "dot on";
      st.textContent = "MediaMTX ONLINE";
      meta.textContent = `LAN: ${data.lan_ip}` + (data.tailscale_ip ? ` · Tailscale: ${data.tailscale_ip}` : "") + ` · API: ${data.api_base}`;
    } else {
      dot.className = "dot";
      st.textContent = "OFFLINE";
      meta.textContent = `MediaMTX not reachable (${data.error}). Run: trilby hub up`;
    }
    recLine.textContent = `Native fMP4 recordings folder: ${data.recordings_dir}`;
    const segSel = document.getElementById("segSelect");
    if (segSel && data.segment_duration && Array.from(segSel.options).some(o => o.value === data.segment_duration)) {
      segSel.value = data.segment_duration;
    }

    const area = document.getElementById("streamsArea");
    if (!data.online) {
      area.innerHTML = `<div class="empty">MediaMTX is offline. Start it with <code>trilby hub up</code>.</div>`;
    } else if (!data.paths.length) {
      area.innerHTML = `<div class="empty">No active streams yet. Publish via SRT (:8890), RTMP (:1935) or WebRTC (:8889), or add an IP camera.</div>`;
    } else {
      const host = previewHost(data);
      area.innerHTML = `<table>
        <thead><tr><th>Stream</th><th>State</th><th>Source</th><th>Received</th><th>Readers</th><th>Actions</th></tr></thead>
        <tbody>
          ${data.paths.map(p => {
            const mb = (p.bytes_received / (1024 * 1024)).toFixed(1);
            const recBtn = p.recording
              ? `<button class="rec-on" onclick='toggleRec(${JSON.stringify(p.name)}, true)'>STOP REC</button>`
              : `<button onclick='toggleRec(${JSON.stringify(p.name)}, false)'>REC (fMP4)</button>`;
            const prevUrl = `http://${host}:8889/${encodeURIComponent(p.name)}`;
            const hlsUrl = `http://${host}:8888/${encodeURIComponent(p.name)}`;
            return `<tr>
              <td><strong>${esc(p.name)}</strong></td>
              <td><span class="badge"><span class="dot ${p.recording ? 'rec' : (p.ready ? 'on' : '')}"></span>${p.recording ? 'REC' : (p.ready ? 'LIVE' : 'IDLE')}</span></td>
              <td>${esc(p.source_type)}</td>
              <td>${mb} MB</td>
              <td>${p.readers_count}</td>
              <td style="display:flex;gap:6px;">${recBtn}<button onclick="window.open('${prevUrl}','_blank')">WebRTC</button><button onclick="window.open('${hlsUrl}','_blank')">HLS</button></td>
            </tr>`;
          }).join("")}
        </tbody>
      </table>`;
    }
    refreshUrls();
    renderRelays(data);
    renderCameras(data);
    if (currentTab === "multiview") {
      renderMultiview(false);
    }
  } catch (e) {
    document.getElementById("hubState").textContent = "UI Error";
  }
}

pollStatus();
setInterval(pollStatus, 2500);
</script>
</body>
</html>
"""


def hub_ui(host: str = "127.0.0.1", port: int = 8765) -> int:
    """Serve the lightweight Trilby Hub studio & multiview web UI."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return  # keep console clean

        def _send_json(self, code: int, obj: Any) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any] | None:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                parsed = json.loads(body)
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None

        def do_GET(self) -> None:
            if self.path == "/" or self.path.startswith("/?"):
                raw = _UI_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if self.path == "/api/status":
                self._send_json(HTTPStatus.OK, get_hub_status_data())
                return
            if self.path == "/api/cameras":
                self._send_json(HTTPStatus.OK, get_cameras_data())
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path == "/api/hub/control":
                data = self._read_json_body()
                action = str((data or {}).get("action", "")).strip().lower()
                if action == "up":
                    rc = hub_up()
                elif action == "stop":
                    rc = hub_stop()
                else:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "action must be 'up' or 'stop'"})
                    return
                self._send_json(HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_GATEWAY, {"ok": rc == 0})
                return

            if self.path == "/api/segment":
                data = self._read_json_body()
                seg = str((data or {}).get("segment", "")).strip()
                rc = hub_set_segment(seg)
                self._send_json(HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST, {"ok": rc == 0})
                return

            if self.path == "/api/relays/add":
                data = self._read_json_body()
                if not data or not data.get("name") or not data.get("url"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "name and url are required"})
                    return
                rc = hub_relay_add(
                    name=str(data["name"]),
                    stream=str(data.get("stream", "cam1")),
                    url=str(data["url"]),
                    audio_copy=bool(data.get("audio_copy", False)),
                )
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                    {"ok": rc == 0, "error": None if rc == 0 else "Invalid relay name or RTMP URL."},
                )
                return

            if self.path in ("/api/relays/start", "/api/relays/stop", "/api/relays/remove"):
                data = self._read_json_body()
                if not data or not data.get("name"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "name is required"})
                    return
                rname = str(data["name"])
                if self.path.endswith("/start"):
                    rc = hub_relay_start(rname)
                elif self.path.endswith("/stop"):
                    rc = hub_relay_stop(rname)
                else:
                    rc = hub_relay_remove(rname)
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_GATEWAY,
                    {"ok": rc == 0, "error": None if rc == 0 else f"Failed on relay '{rname}' (ensure source stream is LIVE)."},
                )
                return

            if self.path == "/api/record":
                data = self._read_json_body()
                if not data or "path" not in data or "record" not in data:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid payload"})
                    return
                rc = hub_record(str(data["path"]), "on" if bool(data["record"]) else "off")
                self._send_json(HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_GATEWAY, {"ok": rc == 0})
                return

            if self.path == "/api/cameras/add":
                data = self._read_json_body()
                if not data or not data.get("name") or not data.get("source"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "name and source are required"})
                    return
                rc = hub_add_camera(
                    name=str(data["name"]),
                    source=str(data["source"]),
                    retention=str(data.get("retention", "0s")),
                    record=bool(data.get("record", False)),
                    on_demand=bool(data.get("on_demand", True)),
                )
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                    {"ok": rc == 0, "error": None if rc == 0 else "Invalid camera name, URL, or retention."},
                )
                return

            if self.path == "/api/cameras/remove":
                data = self._read_json_body()
                if not data or not data.get("name"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "name is required"})
                    return
                rc = hub_remove_camera(str(data["name"]))
                self._send_json(HTTPStatus.OK if rc == 0 else HTTPStatus.NOT_FOUND, {"ok": rc == 0})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Trilby Hub Studio UI v{__version__} running at: http://{host}:{port}")
    print("Press Ctrl+C to stop the web UI (MediaMTX stays running in background).")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nWeb UI stopped.")
    finally:
        server.server_close()
    return 0
