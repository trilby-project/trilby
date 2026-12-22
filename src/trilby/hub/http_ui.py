"""Hardened standalone HTTP Studio & Multiview server (:8765) for Trilby Hub.

Security layers:
  - Per-launch 256-bit CSRF token (`X-Trilby-Token` verified via `hmac.compare_digest`).
  - Strict `Host` header validation against DNS Rebinding.
  - `Content-Type: application/json` enforcement on all POST endpoints (blocks simple-request CSRF).
  - `Origin` verification when present.
  - Bounded `Content-Length` (0..65536 bytes) with safe integer parsing.
  - Strict `Content-Security-Policy` (`script-src 'self'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`.
"""

from __future__ import annotations

import contextlib
import hmac
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import secrets
import threading
from typing import Any
import urllib.parse

from trilby import __version__
from trilby.hub.markers import (
    get_markers_data,
    hub_add_marker,
    hub_clear_markers,
    hub_remove_marker,
    hub_render_marker,
    hub_transcribe_marker,
)
from trilby.hub.runtime import (
    _detect_lan_ip,
    _detect_tailscale_ip,
    hub_set_recordings_dir,
    hub_set_segment,
    hub_stop,
    hub_up,
    list_directories_data,
)
from trilby.hub.streams import (
    get_cameras_data,
    get_hub_status_data,
    get_relays_data,
    hub_add_camera,
    hub_record,
    hub_relay_add,
    hub_relay_remove,
    hub_relay_start,
    hub_relay_stop,
    hub_remove_camera,
)
from trilby.hub.usb_capture import (
    get_usb_sources_data,
    hub_add_usb,
    hub_usb_remove,
    hub_usb_start,
    hub_usb_stop,
    list_audio_sources_data,
    list_v4l2_devices_data,
)
from trilby.hub.storage import _get_recordings_dir_str
from trilby.hub.ui_assets import render_studio_html, render_studio_js

MAX_BODY_BYTES = 65536
_CAPTURE_LOCK = threading.Lock()


def _call_capturing_output(fn, *args: Any, **kwargs: Any) -> tuple[Any, str]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with _CAPTURE_LOCK:
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            res = fn(*args, **kwargs)
    err_txt = err_buf.getvalue().strip() or out_buf.getvalue().strip()
    return res, err_txt


def _run_capturing_err(fn, *args: Any, **kwargs: Any) -> tuple[int, str]:
    rc, err_txt = _call_capturing_output(fn, *args, **kwargs)
    return int(rc), err_txt


def _parse_json_bool(data: dict[str, Any], key: str, default: bool) -> tuple[bool, str | None]:
    if key not in data or data[key] is None:
        return default, None
    val = data[key]
    if isinstance(val, bool):
        return val, None
    return default, f"'{key}' must be a boolean"


def _is_loopback(host: str) -> bool:
    return host in {"127.0.0.1", "localhost", "::1"}


def _build_allowed_hosts(bind_host: str, port: int) -> set[str]:
    base_hosts: set[str] = {bind_host.lower()}
    if bind_host in {"127.0.0.1", "localhost", "::1"}:
        base_hosts.update({"127.0.0.1", "localhost", "[::1]"})
    elif bind_host in {"0.0.0.0", "::"}:
        base_hosts.update({"127.0.0.1", "localhost", "[::1]"})
        lan = _detect_lan_ip()
        if lan:
            base_hosts.add(lan.lower())
        ts = _detect_tailscale_ip()
        if ts:
            base_hosts.add(ts.lower())

    allowed: set[str] = set()
    for h in base_hosts:
        allowed.add(h)
        allowed.add(f"{h}:{port}")
    return allowed


def create_hub_http_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    csrf_token: str | None = None,
    require_access_key: bool | None = None,
) -> tuple[ThreadingHTTPServer, str]:
    """Instantiate `(server, csrf_token)` without blocking (ready for `serve_forever()` or tests).

    When bound to a non-loopback address (or `require_access_key=True`), the page itself is only
    served to clients that open `/?key=<token>`, so LAN peers cannot simply load the panel and
    read the embedded token.
    """
    if require_access_key is None:
        require_access_key = not _is_loopback(host)
    token = csrf_token or secrets.token_urlsafe(32)

    allowed_hosts: set[str] = set()
    html_bytes = render_studio_html(mode="http", csrf_token=token).encode("utf-8")
    js_bytes = render_studio_js().encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def setup(self) -> None:
            super().setup()
            with contextlib.suppress(OSError):
                self.connection.settimeout(15.0)

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _write_security_headers(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "frame-src http: https:; media-src 'self' blob:; connect-src 'self'",
            )

        def _send_bytes(self, code: int, content_type: str, payload: bytes) -> None:
            self.send_response(code)
            self._write_security_headers()
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _send_json(self, code: int, obj: Any) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send_bytes(code, "application/json; charset=utf-8", raw)

        def _check_host(self) -> bool:
            req_host = (self.headers.get("Host") or "").strip().lower()
            if not req_host or req_host not in allowed_hosts:
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden Host header."})
                return False
            return True

        def _check_post_security(self) -> bool:
            if not self._check_host():
                return False

            origin = (self.headers.get("Origin") or "").strip().lower()
            if origin:
                parsed_origin = urllib.parse.urlsplit(origin)
                if parsed_origin.scheme not in {"http", "https"} or parsed_origin.netloc not in allowed_hosts:
                    self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden Origin."})
                    return False

            ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if ctype != "application/json":
                self._send_json(
                    HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                    {"ok": False, "error": "Content-Type must be application/json."},
                )
                return False

            given_token = (self.headers.get("X-Trilby-Token") or "").strip()
            if not given_token or not hmac.compare_digest(given_token, token):
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {"ok": False, "error": "Invalid or missing X-Trilby-Token."},
                )
                return False
            return True

        def _read_json_body(self) -> tuple[dict[str, Any] | None, HTTPStatus | None, str | None]:
            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                return None, HTTPStatus.BAD_REQUEST, "Missing Content-Length."
            try:
                length = int(raw_len)
            except ValueError:
                return None, HTTPStatus.BAD_REQUEST, "Invalid Content-Length."
            if length < 0:
                return None, HTTPStatus.BAD_REQUEST, "Negative Content-Length."
            if length > MAX_BODY_BYTES:
                return None, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Payload exceeds 64 KiB limit."

            body = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                parsed = json.loads(body)
            except json.JSONDecodeError:
                return None, HTTPStatus.BAD_REQUEST, "Malformed JSON payload."
            if not isinstance(parsed, dict):
                return None, HTTPStatus.BAD_REQUEST, "JSON payload must be an object."
            return parsed, None, None

        def do_GET(self) -> None:
            if not self._check_host():
                return
            parts = urllib.parse.urlsplit(self.path)
            route = parts.path

            if route in {"/", "/index.html"}:
                if require_access_key:
                    given = urllib.parse.parse_qs(parts.query).get("key", [""])[0]
                    if given:
                        if hmac.compare_digest(given, token):
                            # Exchange one-time URL key for an HttpOnly session cookie and strip ?key= from the address bar
                            self.send_response(HTTPStatus.FOUND)
                            self._write_security_headers()
                            self.send_header(
                                "Set-Cookie",
                                f"trilby_key={token}; HttpOnly; SameSite=Strict; Path=/",
                            )
                            self.send_header("Location", "/")
                            self.send_header("Cache-Control", "no-store")
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                        self._send_bytes(
                            HTTPStatus.UNAUTHORIZED,
                            "text/plain; charset=utf-8",
                            b"Trilby Hub: invalid access key.\n",
                        )
                        return
                    cookie_val = ""
                    raw_cookie = self.headers.get("Cookie") or ""
                    if raw_cookie:
                        jar: SimpleCookie[str] = SimpleCookie()
                        with contextlib.suppress(Exception):
                            jar.load(raw_cookie)
                        if "trilby_key" in jar:
                            cookie_val = jar["trilby_key"].value
                    if not cookie_val or not hmac.compare_digest(cookie_val, token):
                        self._send_bytes(
                            HTTPStatus.UNAUTHORIZED,
                            "text/plain; charset=utf-8",
                            b"Trilby Hub: open the full URL with ?key=... printed by `trilby hub ui`.\n",
                        )
                        return
                self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", html_bytes)
                return
            if route == "/studio.js":
                self._send_bytes(HTTPStatus.OK, "application/javascript; charset=utf-8", js_bytes)
                return
            if route == "/api/clips/stream":
                qs = urllib.parse.parse_qs(parts.query)
                given_tok = (self.headers.get("X-Trilby-Token") or qs.get("token", [""])[0]).strip()
                if not given_tok or not hmac.compare_digest(given_tok, token):
                    self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Invalid or missing token."})
                    return
                mid = (qs.get("id", [""])[0]).strip()
                fname = (qs.get("file", [""])[0]).strip()
                if not mid or not fname or "/" in fname or "\\" in fname or ".." in fname:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid clip request."})
                    return
                marker = next((m for m in get_markers_data(limit=500) if m.get("id") == mid), None)
                allowed_files = (marker.get("rendered_files") or []) if marker else []
                clip_path = next((Path(p) for p in allowed_files if Path(p).name == fname), None)
                if clip_path is None or clip_path.suffix.lower() != ".mp4" or not clip_path.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Clip not found."})
                    return
                rec_dir = marker.get("recordings_dir") if marker else None
                if not rec_dir and marker and marker.get("file"):
                    rec_dir = str(Path(str(marker["file"])).expanduser().parent.parent)
                if not rec_dir:
                    rec_dir = _get_recordings_dir_str()
                expected_clips_dir = (Path(str(rec_dir)).expanduser() / "clips").resolve()
                try:
                    resolved_clip = clip_path.resolve(strict=True)
                    in_clips = resolved_clip.is_relative_to(expected_clips_dir)
                except OSError:
                    in_clips = False
                if not in_clips or not resolved_clip.is_file():
                    self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Clip path outside clips directory."})
                    return
                clip_path = resolved_clip
                size = clip_path.stat().st_size
                range_hdr = (self.headers.get("Range") or "").strip()
                start, end = 0, max(0, size - 1)
                status_code = HTTPStatus.OK
                if range_hdr.startswith("bytes="):
                    spec = range_hdr[6:].split(",", 1)[0].strip()
                    valid_range = False
                    if "-" in spec and size > 0:
                        s_part, e_part = spec.split("-", 1)
                        try:
                            if s_part == "" and e_part != "":
                                suffix = int(e_part)
                                if suffix > 0:
                                    start = max(0, size - suffix)
                                    end = size - 1
                                    valid_range = True
                            elif s_part != "" and e_part == "":
                                start = int(s_part)
                                end = size - 1
                                valid_range = 0 <= start < size
                            elif s_part != "" and e_part != "":
                                start = int(s_part)
                                raw_end = int(e_part)
                                end = min(size - 1, raw_end)
                                valid_range = 0 <= start <= end < size and raw_end >= start
                        except ValueError:
                            valid_range = False
                    if not valid_range:
                        self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                        self._write_security_headers()
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    status_code = HTTPStatus.PARTIAL_CONTENT
                length = max(0, end - start + 1) if size > 0 else 0
                self.send_response(status_code)
                self._write_security_headers()
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                if status_code == HTTPStatus.PARTIAL_CONTENT:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                if length > 0:
                    with clip_path.open("rb") as fh:
                        fh.seek(start)
                        remaining = length
                        while remaining > 0:
                            chunk = fh.read(min(65536, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                return
            if route.startswith("/api/"):
                given_token = (self.headers.get("X-Trilby-Token") or "").strip()
                if not given_token or not hmac.compare_digest(given_token, token):
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {"ok": False, "error": "Invalid or missing X-Trilby-Token."},
                    )
                    return
            if route == "/api/status":
                self._send_json(HTTPStatus.OK, get_hub_status_data())
                return
            if route == "/api/cameras":
                self._send_json(HTTPStatus.OK, get_cameras_data())
                return
            if route == "/api/relays":
                self._send_json(HTTPStatus.OK, get_relays_data())
                return
            if route == "/api/markers":
                self._send_json(HTTPStatus.OK, get_markers_data())
                return
            if route == "/api/fs/list":
                q_path = urllib.parse.parse_qs(parts.query).get("path", [""])[0]
                self._send_json(HTTPStatus.OK, list_directories_data(q_path))
                return
            if route == "/api/usb":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "detected": list_v4l2_devices_data(),
                        "audio_sources": list_audio_sources_data(),
                        "sources": get_usb_sources_data(),
                    },
                )
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:
            if not self._check_post_security():
                return
            route = urllib.parse.urlsplit(self.path).path
            data, err_code, err_msg = self._read_json_body()
            if data is None:
                self._send_json(err_code or HTTPStatus.BAD_REQUEST, {"ok": False, "error": err_msg})
                return

            if route == "/api/hub/control":
                action = str(data.get("action", "")).strip().lower()
                if action == "up":
                    rc, msg = _run_capturing_err(hub_up)
                elif action == "stop":
                    rc, msg = _run_capturing_err(hub_stop)
                else:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "action must be 'up' or 'stop'"})
                    return
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_GATEWAY,
                    {"ok": rc == 0, "error": None if rc == 0 else msg},
                )
                return

            if route == "/api/segment":
                seg = str(data.get("segment", "")).strip()
                rc, msg = _run_capturing_err(hub_set_segment, seg)
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                    {"ok": rc == 0, "error": None if rc == 0 else msg},
                )
                return

            if route == "/api/record":
                if "path" not in data or "record" not in data or not isinstance(data["record"], bool):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "path and boolean record required"})
                    return
                rc, msg = _run_capturing_err(hub_record, str(data["path"]), "on" if data["record"] else "off")
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_GATEWAY,
                    {"ok": rc == 0, "error": None if rc == 0 else msg},
                )
                return

            if route == "/api/cameras/add":
                if not data.get("name") or not data.get("source"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "name and source are required"})
                    return
                rec_flag, rec_err = _parse_json_bool(data, "record", False)
                od_flag, od_err = _parse_json_bool(data, "on_demand", True)
                if rec_err or od_err:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": rec_err or od_err})
                    return
                rc, msg = _run_capturing_err(
                    hub_add_camera,
                    name=str(data["name"]),
                    source=str(data["source"]),
                    retention=str(data.get("retention", "0s")),
                    record=rec_flag,
                    on_demand=od_flag,
                )
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                    {"ok": rc == 0, "error": None if rc == 0 else msg},
                )
                return

            if route == "/api/cameras/remove":
                if not data.get("name"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "name is required"})
                    return
                rc, msg = _run_capturing_err(hub_remove_camera, str(data["name"]))
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.NOT_FOUND,
                    {"ok": rc == 0, "error": None if rc == 0 else msg},
                )
                return

            if route == "/api/relays/add":
                if not data.get("name") or not data.get("url"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "name and url are required"})
                    return
                ac_flag, ac_err = _parse_json_bool(data, "audio_copy", False)
                if ac_err:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": ac_err})
                    return
                rc, msg = _run_capturing_err(
                    hub_relay_add,
                    name=str(data["name"]),
                    stream=str(data.get("stream", "cam1")),
                    url=str(data["url"]),
                    audio_copy=ac_flag,
                )
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                    {"ok": rc == 0, "error": None if rc == 0 else msg},
                )
                return

            if route in ("/api/relays/start", "/api/relays/stop", "/api/relays/remove"):
                if not data.get("name"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "name is required"})
                    return
                rname = str(data["name"])
                if route.endswith("/start"):
                    rc, msg = _run_capturing_err(hub_relay_start, rname)
                elif route.endswith("/stop"):
                    rc, msg = _run_capturing_err(hub_relay_stop, rname)
                else:
                    rc, msg = _run_capturing_err(hub_relay_remove, rname)
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_GATEWAY,
                    {"ok": rc == 0, "error": None if rc == 0 else msg},
                )
                return

            if route == "/api/markers/add":
                stream = str(data.get("stream", "")).strip()
                if not stream:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "stream is required"})
                    return
                try:
                    pre_roll = int(data.get("pre_roll", 15))
                    duration = int(data.get("duration", 30))
                except (TypeError, ValueError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "pre_roll and duration must be integers"})
                    return
                label = str(data.get("label", ""))
                (rc, entry), err_txt = _call_capturing_output(
                    hub_add_marker,
                    stream=stream,
                    label=label,
                    pre_roll=pre_roll,
                    duration=duration,
                )
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                    {"ok": rc == 0, "marker": entry, "error": None if rc == 0 else err_txt},
                )
                return

            if route == "/api/markers/remove":
                mid = str(data.get("id", "")).strip()
                if not mid:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "id is required"})
                    return
                rc, msg = _run_capturing_err(hub_remove_marker, mid)
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.NOT_FOUND,
                    {"ok": rc == 0, "error": None if rc == 0 else msg},
                )
                return

            if route == "/api/markers/clear":
                stream = str(data.get("stream", "")).strip() or None
                rc, msg = _run_capturing_err(hub_clear_markers, stream)
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                    {"ok": rc == 0, "error": None if rc == 0 else msg},
                )
                return

            if route == "/api/markers/render":
                mid = str(data.get("id", "")).strip()
                if not mid:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "id is required"})
                    return
                layout = str(data.get("layout", "crop")).strip() or "crop"
                subs, subs_err = _parse_json_bool(data, "subs", False)
                clean_audio, clean_err = _parse_json_bool(data, "clean_audio", False)
                if subs_err or clean_err:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": subs_err or clean_err})
                    return
                (rc, rendered), err_txt = _call_capturing_output(
                    hub_render_marker,
                    marker_id=mid,
                    layout=layout,
                    subs=subs,
                    clean_audio=clean_audio,
                )
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                    {"ok": rc == 0, "output_file": rendered, "error": None if rc == 0 else err_txt},
                )
                return

            if route == "/api/markers/transcribe":
                mid = str(data.get("id", "")).strip()
                if not mid:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "id is required"})
                    return
                lang = str(data.get("lang", "es")).strip() or "es"
                model = str(data.get("model", "small")).strip() or "small"
                (rc, srt_file), err_txt = _call_capturing_output(
                    hub_transcribe_marker,
                    marker_id=mid,
                    lang=lang,
                    model=model,
                )
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                    {"ok": rc == 0, "transcript_file": srt_file, "error": None if rc == 0 else err_txt},
                )
                return

            if route == "/api/recordings-dir":
                path_val = str(data.get("path", "")).strip()
                if not path_val:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "path is required"})
                    return
                rc, msg = _run_capturing_err(hub_set_recordings_dir, path_val)
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                    {"ok": rc == 0, "message": msg if rc == 0 else None, "error": None if rc == 0 else msg},
                )
                return

            if route == "/api/usb/add":
                name = str(data.get("name", "")).strip()
                device = str(data.get("device", "")).strip()
                if not name or not device:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "name and device are required"})
                    return
                try:
                    fps = int(data.get("fps", 30))
                except (TypeError, ValueError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "fps must be an integer"})
                    return
                start_flag, start_err = _parse_json_bool(data, "start", True)
                if start_err:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": start_err})
                    return
                rc, msg = _run_capturing_err(
                    hub_add_usb,
                    name=name,
                    device=device,
                    size=str(data.get("size", "1920x1080")),
                    fps=fps,
                    input_format=str(data.get("input_format", "mjpeg")),
                    encoder=str(data.get("encoder", "auto")),
                    bitrate=str(data.get("bitrate", "6000k")),
                    audio=str(data.get("audio", "none")),
                    start_now=start_flag,
                )
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                    {"ok": rc == 0, "error": None if rc == 0 else msg},
                )
                return

            if route in ("/api/usb/start", "/api/usb/stop", "/api/usb/remove"):
                uname = str(data.get("name", "")).strip()
                if not uname:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "name is required"})
                    return
                if route.endswith("/start"):
                    rc, msg = _run_capturing_err(hub_usb_start, uname)
                elif route.endswith("/stop"):
                    rc, msg = _run_capturing_err(hub_usb_stop, uname)
                else:
                    rc, msg = _run_capturing_err(hub_usb_remove, uname)
                self._send_json(
                    HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_GATEWAY,
                    {"ok": rc == 0, "error": None if rc == 0 else msg},
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not found"})

    server = ThreadingHTTPServer((host, port), Handler)
    actual_port = int(server.server_address[1])
    allowed_hosts.update(_build_allowed_hosts(host, actual_port))
    return server, token


def hub_ui(host: str = "127.0.0.1", port: int = 8765) -> int:
    """Serve the Trilby Hub studio & multiview web UI."""
    server, token = create_hub_http_server(host=host, port=port)
    actual_port = server.server_address[1]
    if _is_loopback(host):
        print(f"Trilby Hub Studio UI v{__version__} running at: http://{host}:{actual_port}")
    else:
        shown = _detect_lan_ip() if host in {"0.0.0.0", "::"} else host
        print(f"Trilby Hub Studio UI v{__version__} running at: http://{shown}:{actual_port}/?key={token}")
        print(
            "WARN: Web UI is reachable from the network. Anyone with the full URL above (including the key) "
            "can control the Hub. A new key is generated on every start. "
            "Prefer an SSH tunnel, Tailscale, or Cockpit (:9090) for remote access."
        )
    print("Press Ctrl+C to stop the web UI (MediaMTX stays running in background).")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nWeb UI stopped.")
    finally:
        server.server_close()
    return 0
