"""Persistent configuration, atomic locked storage, secret masking, and YAML rendering for Trilby Hub."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from typing import Any
import urllib.parse

CONFIG_DIR = Path(
    os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")
) / "trilby" / "hub"
MEDIAMTX_YML = CONFIG_DIR / "mediamtx.yml"
PID_FILE = CONFIG_DIR / "mediamtx.pid"
STATE_FILE = CONFIG_DIR / "state.json"
CAMERAS_FILE = CONFIG_DIR / "cameras.json"
RELAYS_FILE = CONFIG_DIR / "relays.json"
MARKERS_FILE = CONFIG_DIR / "markers.json"
USB_FILE = CONFIG_DIR / "usb.json"
RELAYS_LOG_DIR = CONFIG_DIR / "relays"
USB_LOG_DIR = CONFIG_DIR / "usb"

CONTAINER_NAME = "trilby-hub-mediamtx"
MEDIAMTX_IMAGE = os.environ.get("TRILBY_MEDIAMTX_IMAGE", "docker.io/bluenviron/mediamtx:1.12.2")
DEFAULT_API_BASE = "http://127.0.0.1:9997"

ALLOWED_SOURCE_SCHEMES = ("rtsp://", "rtsps://", "rtmp://", "rtmps://", "srt://", "http://", "https://")
ALLOWED_RELAY_SCHEMES = ("rtmp://", "rtmps://")

_STREAM_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_DURATION_RE = re.compile(r"^(\d+)([smhd])$")
_SENSITIVE_QUERY_KEYS = {
    "token",
    "key",
    "pass",
    "password",
    "passphrase",
    "secret",
    "auth",
    "streamkey",
    "api_key",
    "apikey",
    "jwt",
    "sig",
    "signature",
}

_STORAGE_LOCK = threading.RLock()
_LOCK_STATE = threading.local()


def ensure_private_dir(path: Path) -> None:
    """Create directory with 0700 permissions so local secrets are restricted to the owner."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        path.chmod(0o700)


@contextlib.contextmanager
def _file_lock(directory: Path):
    ensure_private_dir(directory)
    lock_path = directory / ".hub.lock"
    key = str(lock_path.resolve())
    with _STORAGE_LOCK:
        depths: dict[str, int] = getattr(_LOCK_STATE, "depths", None) or {}
        _LOCK_STATE.depths = depths
        if depths.get(key, 0) > 0:
            depths[key] += 1
            try:
                yield
            finally:
                depths[key] -= 1
            return

        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            depths[key] = 1
            try:
                yield
            finally:
                depths.pop(key, None)
        finally:
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


def _fsync_dir(directory: Path) -> None:
    try:
        dfd = os.open(str(directory), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def atomic_write_private_text(path: Path, content: str) -> None:
    """Atomically write `content` to `path` with mode 0600 under an exclusive lock."""
    with _file_lock(path.parent):
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
            with contextlib.suppress(OSError):
                path.chmod(0o600)
            _fsync_dir(path.parent)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise


def open_private_log(path: Path, max_bytes: int = 5 * 1024 * 1024):
    """Open an append-only log file with strict 0600 permissions and size-based rotation."""
    ensure_private_dir(path.parent)
    if max_bytes > 0 and path.is_file():
        with contextlib.suppress(OSError):
            if path.stat().st_size >= max_bytes:
                rotated = path.with_name(f"{path.name}.1")
                os.replace(path, rotated)
                with contextlib.suppress(OSError):
                    rotated.chmod(0o600)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with contextlib.suppress(OSError):
        os.fchmod(fd, 0o600)
    return os.fdopen(fd, "ab")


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
    cleaned = str(name or "").strip().strip("/")
    if not cleaned or cleaned == "all_others" or ".." in cleaned or not _STREAM_NAME_RE.match(cleaned):
        raise ValueError(
            f"Invalid stream/camera name '{name}'. Use letters, digits, '_', '-' (e.g. 'cam_patio')."
        )
    return cleaned


def _validate_media_url(url: str, allowed_schemes: tuple[str, ...]) -> str:
    """Validate URL scheme and reject control characters or whitespace (prevents YAML/CLI injection)."""
    if not isinstance(url, str):
        raise ValueError("URL must be a string.")
    cleaned = url.strip()
    if not cleaned:
        raise ValueError("URL cannot be empty.")
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in cleaned):
        raise ValueError("URL must not contain control characters, newlines, or whitespace.")
    if not cleaned.lower().startswith(allowed_schemes):
        raise ValueError(
            f"Unsupported URL '{url}'. Must start with one of: {', '.join(allowed_schemes)}"
        )
    parsed = urllib.parse.urlsplit(cleaned)
    if not parsed.hostname:
        raise ValueError(f"URL '{url}' is missing a valid hostname.")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError(f"URL '{url}' has an invalid port: {exc}") from exc
    return cleaned


def _mask_query_string(query: str) -> str:
    if not query:
        return ""
    pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
    masked_pairs: list[tuple[str, str]] = []
    for k, v in pairs:
        low_k = k.lower()
        if low_k in _SENSITIVE_QUERY_KEYS or any(tok in low_k for tok in ("pass", "token", "secret", "key", "auth")):
            masked_pairs.append((k, "***"))
        else:
            masked_pairs.append((k, v))
    return urllib.parse.urlencode(masked_pairs)


def _mask_url_credentials(url: str) -> str:
    """Mask userinfo password and sensitive query tokens in media URLs for safe display."""
    try:
        parsed = urllib.parse.urlsplit(url)
        parsed_port = parsed.port
    except ValueError:
        return "***"
    netloc = parsed.netloc
    if parsed.password is not None:
        user = parsed.username or ""
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        port = f":{parsed_port}" if parsed_port else ""
        netloc = f"{user}:***@{host}{port}" if user else f"***@{host}{port}"
    masked_query = _mask_query_string(parsed.query)
    return urllib.parse.urlunsplit((parsed.scheme, netloc, parsed.path, masked_query, ""))


def _mask_rtmp_url(url: str) -> str:
    """Mask stream key and query tokens in RTMP/RTMPS URLs (1-segment and multi-segment paths)."""
    masked = _mask_url_credentials(url)
    parsed = urllib.parse.urlsplit(masked)
    parts = [p for p in parsed.path.split("/") if p]
    if parts:
        key = parts[-1]
        parts[-1] = f"***{key[-4:]}" if len(key) > 6 else "***"
        new_path = "/" + "/".join(parts)
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, new_path, parsed.query, ""))
    return masked


def _render_mediamtx_yml(
    record_base: str,
    segment_duration: str = "10m",
    default_retention: str = "0s",
    cameras: dict[str, dict[str, Any]] | None = None,
) -> str:
    """Render MediaMTX YAML safely, rejecting control chars and JSON-quoting all scalar paths/URLs."""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in str(record_base)):
        raise ValueError("Invalid control character in recordings directory path.")
    norm_seg = _normalize_duration(segment_duration)
    norm_ret = _normalize_duration(default_retention)
    safe_record_path = json.dumps(f"{record_base}/%path/%Y-%m-%d_%H-%M-%S")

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
        f"  recordPath: {safe_record_path}",
        "",
        "paths:",
    ]

    for raw_name, cfg in sorted((cameras or {}).items()):
        cam_name = _validate_stream_name(raw_name)
        raw_source = str(cfg.get("source", "")).strip()
        if not raw_source:
            continue
        valid_source = _validate_media_url(raw_source, ALLOWED_SOURCE_SCHEMES)
        record = bool(cfg.get("record", False))
        # Continuous recording requires pulling continuously (sourceOnDemand: no)
        on_demand = False if record else bool(cfg.get("on_demand", True))
        retention = _normalize_duration(str(cfg.get("retention", "0s")))
        lines.extend([
            f"  {cam_name}:",
            f"    source: {json.dumps(valid_source)}",
            f"    sourceOnDemand: {'yes' if on_demand else 'no'}",
            f"    record: {'yes' if record else 'no'}",
            f"    recordDeleteAfter: {retention}",
        ])

    lines.append("  all_others:")
    return "\n".join(lines) + "\n"


def _quarantine_corrupt_file(path: Path) -> None:
    """Move a corrupt JSON file aside (never silently overwrite it with empty {})."""
    import time as _time

    stamp = int(_time.time())
    backup = path.with_name(f"{path.name}.corrupt-{stamp}")
    with contextlib.suppress(OSError):
        os.replace(path, backup)
        _fsync_dir(path.parent)


def _load_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with _file_lock(path.parent):
        raw = path.read_text(encoding="utf-8")
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            _quarantine_corrupt_file(path)
            raise
        if not isinstance(data, dict):
            _quarantine_corrupt_file(path)
            raise ValueError(f"Expected JSON object in '{path}'.")
        return data


def update_json_dict(path: Path, mutator) -> dict[str, Any]:
    """Transactionally load, mutate, and atomically save a JSON dict under one exclusive lock."""
    with _file_lock(path.parent):
        if path.is_file():
            raw = path.read_text(encoding="utf-8")
            if raw.strip():
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    _quarantine_corrupt_file(path)
                    raise
                if not isinstance(data, dict):
                    _quarantine_corrupt_file(path)
                    raise ValueError(f"Expected JSON object in '{path}'.")
            else:
                data = {}
        else:
            data = {}
        result = mutator(data)
        final_data = result if isinstance(result, dict) else data
        atomic_write_private_text(path, json.dumps(final_data, indent=2, ensure_ascii=False) + "\n")
        return final_data


def _load_cameras(cameras_file: Path | None = None) -> dict[str, dict[str, Any]]:
    path = cameras_file or CAMERAS_FILE
    try:
        return _load_json_dict(path)
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def _save_cameras(cameras: dict[str, dict[str, Any]], cameras_file: Path | None = None) -> None:
    path = cameras_file or CAMERAS_FILE
    atomic_write_private_text(path, json.dumps(cameras, indent=2, ensure_ascii=False) + "\n")


def _load_relays(relays_file: Path | None = None) -> dict[str, dict[str, Any]]:
    path = relays_file or RELAYS_FILE
    try:
        return _load_json_dict(path)
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def _save_relays(relays: dict[str, dict[str, Any]], relays_file: Path | None = None) -> None:
    path = relays_file or RELAYS_FILE
    atomic_write_private_text(path, json.dumps(relays, indent=2, ensure_ascii=False) + "\n")


def _load_state(state_file: Path | None = None) -> dict[str, Any]:
    path = state_file or STATE_FILE
    try:
        return _load_json_dict(path)
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def _save_state(state: dict[str, Any], state_file: Path | None = None) -> None:
    path = state_file or STATE_FILE
    atomic_write_private_text(path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")


def _default_recordings_dir() -> Path:
    for candidate in ("Vídeos", "Videos"):
        p = Path.home() / candidate
        if p.is_dir():
            return p / "TrilbyHub"
    return Path.home() / "TrilbyHub"


def _get_recordings_dir_str() -> str:
    data = _load_state()
    if data.get("recordings_dir"):
        return str(data["recordings_dir"])
    return str(_default_recordings_dir())


def _get_segment_duration_str() -> str:
    data = _load_state()
    if data.get("segment_duration"):
        return str(data["segment_duration"])
    return "10m"
