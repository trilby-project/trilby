"""MediaMTX runtime orchestration (Podman / native), zombie-safe PID tracking, and IP caching."""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import Any
import urllib.error
import urllib.request

from trilby.hub.storage import (
    CONFIG_DIR,
    CONTAINER_NAME,
    DEFAULT_API_BASE,
    MEDIAMTX_IMAGE,
    MEDIAMTX_YML,
    PID_FILE,
    atomic_write_private_text,
    ensure_private_dir,
    open_private_log,
    _default_recordings_dir,
    _load_cameras,
    _load_relays,
    _load_state,
    _normalize_duration,
    _render_mediamtx_yml,
    _save_relays,
    _save_state,
    _validate_stream_name,
)

_CONTROL_LOCK = threading.Lock()
_IP_CACHE: dict[str, tuple[float, Any]] = {}
_IP_CACHE_TTL_SEC = 30.0


def _api_request(
    method: str,
    endpoint: str,
    body: dict[str, Any] | None = None,
    api_base: str = DEFAULT_API_BASE,
    timeout: float = 2.5,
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


def reap_children(pid: int | None = None) -> None:
    """Reap a specific terminated child PID without stealing exit codes from unrelated Popen children."""
    if not isinstance(pid, int) or pid <= 0:
        return
    with contextlib.suppress(ChildProcessError, OSError):
        os.waitpid(pid, os.WNOHANG)


def _proc_start_time(pid: int) -> int | None:
    """Return kernel process starttime (jiffies) from /proc/<pid>/stat to guard against PID reuse."""
    proc_stat = Path(f"/proc/{pid}/stat")
    if not proc_stat.is_file():
        return None
    try:
        raw = proc_stat.read_text(encoding="utf-8", errors="replace")
        rparen = raw.rfind(")")
        if rparen == -1:
            return None
        after = raw[rparen + 1 :].strip().split()
        # Field 22 in /proc/<pid>/stat is index 19 after the closing ')' (state is field 3 -> index 0)
        if len(after) > 19:
            return int(after[19])
    except (OSError, ValueError):
        return None
    return None


def _pid_alive(
    pid: int | None,
    expected_comm: str | None = None,
    expected_starttime: int | None = None,
) -> bool:
    """Return True only if `pid` exists, is NOT a zombie ('Z'/'X'), and matches identity/starttime."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    reap_children(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    except OSError:
        return False

    proc_stat = Path(f"/proc/{pid}/stat")
    if proc_stat.is_file():
        try:
            raw = proc_stat.read_text(encoding="utf-8", errors="replace")
            rparen = raw.rfind(")")
            if rparen != -1:
                after = raw[rparen + 1 :].strip().split()
                if after and after[0] in {"Z", "X", "x"}:
                    return False
                if expected_starttime is not None and len(after) > 19:
                    if int(after[19]) != int(expected_starttime):
                        return False
            if expected_comm:
                cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="replace")
                comm = raw[raw.find("(") + 1 : rparen] if rparen != -1 else ""
                if expected_comm not in cmdline and expected_comm not in comm:
                    return False
        except (OSError, ValueError):
            return False
        return True

    # Non-Linux POSIX fallback (e.g. BSD / macOS)
    ps_bin = shutil.which("ps")
    if ps_bin:
        try:
            res = subprocess.run(
                [ps_bin, "-p", str(pid), "-o", "state=,comm="],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if res.returncode != 0 or not res.stdout.strip():
                return False
            parts = res.stdout.strip().split(None, 1)
            if parts and parts[0].upper().startswith("Z"):
                return False
            if expected_comm and len(parts) > 1 and expected_comm not in parts[1]:
                return False
        except (OSError, subprocess.TimeoutExpired):
            pass
    return True


def terminate_pid_gracefully(
    pid: int | None,
    *,
    expected_comm: str | None = None,
    expected_starttime: int | None = None,
    pgid: bool = False,
    timeout: float = 2.0,
) -> bool:
    """Send SIGTERM (escalating to SIGKILL after `timeout`) and confirm process exit."""
    if not isinstance(pid, int) or pid <= 0:
        return True
    if not _pid_alive(pid, expected_comm=expected_comm, expected_starttime=expected_starttime):
        return True

    def _send(sig: int) -> None:
        if pgid:
            try:
                os.killpg(pid, sig)
                return
            except OSError:
                pass
        with contextlib.suppress(OSError):
            os.kill(pid, sig)

    _send(signal.SIGTERM)
    deadline = time.monotonic() + max(0.2, timeout)
    while time.monotonic() < deadline:
        reap_children(pid)
        if not _pid_alive(pid, expected_comm=expected_comm, expected_starttime=expected_starttime):
            return True
        time.sleep(0.08)

    _send(signal.SIGKILL)
    kill_deadline = time.monotonic() + 1.0
    while time.monotonic() < kill_deadline:
        reap_children(pid)
        if not _pid_alive(pid, expected_comm=expected_comm, expected_starttime=expected_starttime):
            return True
        time.sleep(0.08)
    return not _pid_alive(pid, expected_comm=expected_comm, expected_starttime=expected_starttime)


def _detect_lan_ip() -> str:
    now = time.monotonic()
    cached = _IP_CACHE.get("lan")
    if cached and (now - cached[0]) < _IP_CACHE_TTL_SEC:
        return str(cached[1])
    ip = "127.0.0.1"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
    except OSError:
        ip = "127.0.0.1"
    _IP_CACHE["lan"] = (now, ip)
    return ip


def _detect_tailscale_ip() -> str | None:
    now = time.monotonic()
    cached = _IP_CACHE.get("ts")
    if cached and (now - cached[0]) < _IP_CACHE_TTL_SEC:
        return cached[1]
    ts = shutil.which("tailscale")
    ip: str | None = None
    if ts:
        try:
            res = subprocess.run([ts, "ip", "-4"], capture_output=True, text=True, timeout=1.5, check=False)
            if res.returncode == 0 and res.stdout.strip():
                ip = res.stdout.strip().splitlines()[0]
        except (OSError, subprocess.TimeoutExpired):
            ip = None
    _IP_CACHE["ts"] = (now, ip)
    return ip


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
    runtime: str | None = None,
    recordings_dir: str | None = None,
    segment_duration: str | None = None,
    retention: str | None = None,
) -> int:
    """Generate mediamtx.yml and start MediaMTX via Podman (rootless) or native binary.

    Preserves previous settings from `state.json` whenever arguments are None.
    """
    with _CONTROL_LOCK:
        prev_state = _load_state()
        req_runtime = runtime if runtime is not None else str(prev_state.get("runtime_requested", "auto"))
        eff_seg = segment_duration if segment_duration is not None else str(prev_state.get("segment_duration", "10m"))
        eff_ret = retention if retention is not None else str(prev_state.get("retention", "0s"))
        eff_rec_str = recordings_dir if recordings_dir is not None else prev_state.get("recordings_dir")

        chosen = _select_runtime(req_runtime)
        if chosen == "none":
            print(
                "ERROR: Neither 'podman' nor native 'mediamtx' binary was found.\n"
                "On Fedora/Rocky install Podman: sudo dnf install podman\n"
                "Or install native MediaMTX: https://github.com/bluenviron/mediamtx/releases",
                file=sys.stderr,
            )
            return 1

        try:
            norm_seg = _normalize_duration(eff_seg)
            norm_ret = _normalize_duration(eff_ret)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

        if norm_seg == "0s":
            print("ERROR: Segment duration must be > 0 (e.g. 5m, 10m, 15m, 30m, 1h).", file=sys.stderr)
            return 1

        rec_dir = Path(eff_rec_str).expanduser().resolve() if eff_rec_str else _default_recordings_dir()
        ensure_private_dir(CONFIG_DIR)
        rec_dir.mkdir(parents=True, exist_ok=True)

        # Check if MediaMTX is already running
        code, _ = _api_request("GET", "/v3/config/global/get", timeout=1.0)
        if code == 200:
            if segment_duration is not None or retention is not None:
                patch_body: dict[str, Any] = {}
                if segment_duration is not None:
                    patch_body["recordSegmentDuration"] = norm_seg
                if retention is not None:
                    patch_body["recordDeleteAfter"] = norm_ret
                _api_request("PATCH", "/v3/config/pathdefaults/patch", patch_body)
                prev_state.update({"segment_duration": norm_seg, "retention": norm_ret})
                _save_state(prev_state)
                print(f"Trilby Hub is already ONLINE; applied updated settings (segment={norm_seg}, retention={norm_ret}).")
            else:
                print("Trilby Hub (MediaMTX) is already running on 127.0.0.1:9997.")
            return 0

        cameras = _load_cameras()
        record_base = "/recordings" if chosen == "podman" else str(rec_dir)
        try:
            yml_text = _render_mediamtx_yml(record_base, norm_seg, norm_ret, cameras=cameras)
        except ValueError as exc:
            print(f"ERROR rendering mediamtx.yml: {exc}", file=sys.stderr)
            return 1

        atomic_write_private_text(MEDIAMTX_YML, yml_text)
        _save_state(
            {
                "runtime": chosen,
                "runtime_requested": req_runtime,
                "recordings_dir": str(rec_dir),
                "segment_duration": norm_seg,
                "retention": norm_ret,
                "config_file": str(MEDIAMTX_YML),
                "started_at": time.time(),
                "rec_started_at": {},
            }
        )

        if chosen == "podman":
            podman = shutil.which("podman")
            if not podman:
                print("ERROR: 'podman' not found.", file=sys.stderr)
                return 1
            subprocess.run([podman, "rm", "-f", CONTAINER_NAME], capture_output=True, check=False)
            # Fall back to :latest already cached locally if pinned tag isn't pulled and network is offline
            img_to_run = MEDIAMTX_IMAGE
            inspect_pinned = subprocess.run([podman, "image", "exists", img_to_run], capture_output=True, check=False)
            if inspect_pinned.returncode != 0:
                fallback_latest = "docker.io/bluenviron/mediamtx:latest"
                if subprocess.run([podman, "image", "exists", fallback_latest], capture_output=True, check=False).returncode == 0:
                    img_to_run = fallback_latest

            print(f"==> Starting MediaMTX via rootless Podman ({img_to_run})...")
            tz_mount: list[str] = []
            if Path("/etc/localtime").exists():
                tz_mount = ["-v", "/etc/localtime:/etc/localtime:ro"]
            cmd = [
                podman,
                "run",
                "-d",
                "--name",
                CONTAINER_NAME,
                "--network=host",
                "--security-opt",
                "label=disable",
                *tz_mount,
                "-v",
                f"{MEDIAMTX_YML}:/mediamtx.yml:ro",
                "-v",
                f"{rec_dir}:/recordings:rw",
                img_to_run,
                "/mediamtx.yml",
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if res.returncode != 0:
                if res.stderr:
                    print(res.stderr.strip(), file=sys.stderr)
                return res.returncode
        else:
            mtx = shutil.which("mediamtx")
            if not mtx:
                print("ERROR: native 'mediamtx' binary not found in PATH.", file=sys.stderr)
                return 1
            log_file = CONFIG_DIR / "mediamtx.log"
            print(f"==> Starting native MediaMTX ({mtx})...")
            with open_private_log(log_file) as lf:
                proc = subprocess.Popen(
                    [mtx, str(MEDIAMTX_YML)],
                    stdout=lf,
                    stderr=lf,
                    start_new_session=True,
                )
            atomic_write_private_text(
                PID_FILE,
                json.dumps({"pid": proc.pid, "proc_starttime": _proc_start_time(proc.pid)}) + "\n",
            )

        for _ in range(15):
            c, _ = _api_request("GET", "/v3/config/global/get", timeout=1.0)
            if c == 200:
                print(f"Trilby Hub is ONLINE ({chosen}).")
                print(f"  Recordings (fMP4, {norm_seg} segments): {rec_dir}")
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
    """Stop MediaMTX cleanly (Podman container and/or native PID) and terminate active RTMP relays."""
    with _CONTROL_LOCK:
        stopped = False
        had_error = False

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
            else:
                err_low = (res.stderr or "").lower()
                if "no such container" not in err_low and "no container with name" not in err_low:
                    print(
                        f"ERROR: podman rm -f '{CONTAINER_NAME}' failed (code {res.returncode}): "
                        f"{(res.stderr or '').strip()}",
                        file=sys.stderr,
                    )
                    had_error = True

        if PID_FILE.is_file():
            keep_pid_file = False
            try:
                raw_pid = PID_FILE.read_text(encoding="utf-8").strip()
                pid: int | None = None
                proc_start: int | None = None
                if raw_pid.startswith("{"):
                    parsed = json.loads(raw_pid)
                    if isinstance(parsed, dict) and isinstance(parsed.get("pid"), int):
                        pid = parsed["pid"]
                        if isinstance(parsed.get("proc_starttime"), int):
                            proc_start = parsed["proc_starttime"]
                elif raw_pid:
                    pid = int(raw_pid)

                if pid is not None and _pid_alive(pid, expected_comm="mediamtx", expected_starttime=proc_start):
                    ok = terminate_pid_gracefully(
                        pid,
                        expected_comm="mediamtx",
                        expected_starttime=proc_start,
                        pgid=True,
                        timeout=3.0,
                    )
                    if ok:
                        print(f"Stopped native MediaMTX (PID {pid}).")
                        stopped = True
                    else:
                        print(f"ERROR: Native MediaMTX (PID {pid}) did not terminate.", file=sys.stderr)
                        had_error = True
                        keep_pid_file = True
            except (ValueError, json.JSONDecodeError, OSError) as exc:
                print(f"WARN: Could not read native MediaMTX PID file: {exc}", file=sys.stderr)
            if not keep_pid_file:
                PID_FILE.unlink(missing_ok=True)

        if not stopped and not had_error:
            print("Trilby Hub was not running.")

        relays = _load_relays()
        changed = False
        for rname, rcfg in relays.items():
            rpid = rcfg.get("pid")
            rstart = rcfg.get("proc_starttime")
            alive_sup = _pid_alive(rpid, expected_comm="relay_supervisor", expected_starttime=rstart)
            alive_ff = _pid_alive(rpid, expected_comm="ffmpeg", expected_starttime=rstart)
            if alive_sup or alive_ff:
                terminate_pid_gracefully(
                    rpid,
                    expected_comm="relay_supervisor" if alive_sup else "ffmpeg",
                    expected_starttime=rstart,
                    pgid=True,
                )
                print(f"Stopped RTMP relay '{rname}' (PID {rpid}).")
            if rpid is not None or rcfg.get("started_at") is not None or rcfg.get("status") not in (None, "stopped"):
                rcfg["pid"] = None
                rcfg["proc_starttime"] = None
                rcfg["started_at"] = None
                rcfg["status"] = "stopped"
                rcfg["restarts"] = 0
                rcfg["last_error"] = None
                changed = True
        if changed:
            _save_relays(relays)
        from trilby.hub.usb_capture import _load_usb_sources, _save_usb_sources

        usb_sources = _load_usb_sources()
        usb_changed = False
        for uname, ucfg in usb_sources.items():
            upid = ucfg.get("pid")
            ustart = ucfg.get("proc_starttime")
            if _pid_alive(upid, expected_comm="ffmpeg", expected_starttime=ustart):
                terminate_pid_gracefully(upid, expected_comm="ffmpeg", expected_starttime=ustart)
                print(f"Stopped USB capture '{uname}' (PID {upid}).")
            if upid is not None or ucfg.get("encoder_active"):
                ucfg["pid"] = None
                ucfg["proc_starttime"] = None
                ucfg["encoder_active"] = ""
                usb_changed = True
        if usb_changed:
            _save_usb_sources(usb_sources)
        state = _load_state()
        if state.get("started_at") is not None or state.get("rec_started_at"):
            state["started_at"] = None
            state["rec_started_at"] = {}
            _save_state(state)
        reap_children()
        return 1 if had_error else 0


def hub_set_segment(segment_duration: str, api_base: str = DEFAULT_API_BASE) -> int:
    """Update fMP4 recording segment duration (e.g. 5m, 10m, 15m, 30m, 1h, continuous) live and persistently."""
    raw = (segment_duration or "").strip().lower()
    if raw in {"continuous", "single", "full", "until-stop"}:
        segment_duration = "24h"
    try:
        norm = _normalize_duration(segment_duration)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if norm == "0s":
        print("ERROR: Segment duration must be > 0 (e.g. 5m, 10m, 15m, 30m, 1h, continuous).", file=sys.stderr)
        return 1

    state = _load_state()
    state["segment_duration"] = norm
    _save_state(state)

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


def _allowed_storage_roots() -> tuple[Path, ...]:
    """Return allowed base roots for recordings_dir and the UI folder picker."""
    import tempfile

    roots: list[Path] = [Path.home().resolve()]
    for raw in ("/run/media", "/media", "/mnt", "/srv", tempfile.gettempdir()):
        try:
            roots.append(Path(raw).resolve())
        except OSError:
            roots.append(Path(raw))
    return tuple(roots)


def _is_allowed_storage_path(target: Path) -> bool:
    try:
        resolved = target.resolve()
    except OSError:
        return False
    return any(resolved == root or resolved.is_relative_to(root) for root in _allowed_storage_roots())


def hub_set_recordings_dir(recordings_dir: str, api_base: str = DEFAULT_API_BASE) -> int:
    """Persist a custom fMP4 recordings directory (creating it if needed)."""
    raw = (recordings_dir or "").strip()
    if not raw or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        print("ERROR: Recordings folder path is empty or contains invalid characters.", file=sys.stderr)
        return 1
    target = Path(raw).expanduser().resolve()
    if not _is_allowed_storage_path(target):
        print(
            f"ERROR: Recordings folder '{target}' is outside allowed user/storage roots "
            "(home, /run/media, /media, /mnt, /srv).",
            file=sys.stderr,
        )
        return 1
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"ERROR: Cannot create recordings folder '{target}': {exc}", file=sys.stderr)
        return 1

    state = _load_state()
    state["recordings_dir"] = str(target)
    _save_state(state)

    code, _ = _api_request("GET", "/v3/config/global/get", api_base=api_base, timeout=1.0)
    if code == 200:
        print(f"Recordings folder saved: {target} (restart Hub — Stop -> Start — to apply).")
    else:
        print(f"Recordings folder saved: {target}")
    return 0


def list_directories_data(path_str: str | None = None) -> dict[str, Any]:
    """List subdirectories of `path_str` for the safe UI folder picker (both :8765 and Cockpit)."""
    home = Path.home().resolve()
    raw = (path_str or "").strip()
    target = Path(raw).expanduser() if raw else home
    try:
        target = target.resolve()
    except OSError:
        target = home
    if not _is_allowed_storage_path(target):
        target = home
    while not target.is_dir() and target != target.parent:
        target = target.parent
    if not target.is_dir() or not _is_allowed_storage_path(target):
        target = home

    dirs: list[dict[str, str]] = []
    try:
        for entry in sorted(target.iterdir(), key=lambda p: p.name.lower()):
            if entry.name.startswith("."):
                continue
            try:
                if entry.is_dir():
                    dirs.append({"name": entry.name, "path": str(entry)})
            except OSError:
                continue
    except OSError:
        pass

    quick: list[dict[str, str]] = [{"name": "Home", "path": str(home)}]
    for cand in ("Vídeos", "Videos"):
        p = home / cand
        if p.is_dir():
            quick.append({"name": cand, "path": str(p)})
    for extra_name, extra_path in (("Disks (/run/media)", Path("/run/media") / home.name), ("Mounts (/mnt)", Path("/mnt"))):
        if extra_path.is_dir():
            quick.append({"name": extra_name, "path": str(extra_path)})

    parent_dir = (
        str(target.parent)
        if target.parent != target and _is_allowed_storage_path(target.parent)
        else None
    )
    return {
        "path": str(target),
        "parent": parent_dir,
        "dirs": dirs[:200],
        "quick": quick,
    }


def hub_list_dirs(path_str: str | None = None) -> int:
    print(json.dumps(list_directories_data(path_str), ensure_ascii=False))
    return 0


def build_stream_urls(stream_name: str = "cam1") -> dict[str, Any]:
    clean_stream = _validate_stream_name(stream_name)
    lan_ip = _detect_lan_ip()
    ts_ip = _detect_tailscale_ip()

    def _for_host(host: str) -> dict[str, str]:
        return {
            "srt_publish": f"srt://{host}:8890?streamid=publish:{clean_stream}&pkt_size=1316",
            "srt_read": f"srt://{host}:8890?streamid=read:{clean_stream}",
            "rtsp_read": f"rtsp://{host}:8554/{clean_stream}",
            "rtmp_publish": f"rtmp://{host}:1935/{clean_stream}",
            "webrtc_preview": f"http://{host}:8889/{clean_stream}",
            "webrtc_publish": f"http://{host}:8889/{clean_stream}/publish",
        }

    result: dict[str, Any] = {
        "stream": clean_stream,
        "lan_ip": lan_ip,
        "lan": _for_host(lan_ip),
        "obs_local_rtsp": f"rtsp://127.0.0.1:8554/{clean_stream}",
    }
    if ts_ip:
        result["tailscale_ip"] = ts_ip
        result["tailscale"] = _for_host(ts_ip)
    return result


def hub_urls(stream_name: str = "cam1") -> int:
    try:
        u = build_stream_urls(stream_name)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    lan = u["lan"]
    print(f"Trilby Hub URLs for stream '{u['stream']}' (LAN IP: {u['lan_ip']})")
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
