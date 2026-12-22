"""Direct USB webcam & HDMI-to-USB capture card ingest (V4L2 → MediaMTX RTSP) for Trilby Hub."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from trilby.encoders import get_ffmpeg_encoders, select_h264_video_args
from trilby.hub.runtime import _pid_alive, _proc_start_time, reap_children, terminate_pid_gracefully
from trilby.hub.storage import (
    USB_FILE,
    USB_LOG_DIR,
    _load_json_dict,
    _validate_stream_name,
    atomic_write_private_text,
    open_private_log,
    update_json_dict,
)

_DEV_VIDEO_RE = re.compile(r"^/dev/video\d+$")
_SIZE_RE = re.compile(r"^(\d{3,4})x(\d{3,4})$")
_BITRATE_RE = re.compile(r"^(\d{1,9})([kKmM]?)$")
_AUDIO_SRC_RE = re.compile(r"^[A-Za-z0-9._:@/-]+$")
_ALLOWED_INPUT_FORMATS = frozenset({"mjpeg", "yuyv422", "yuyv", "nv12", "h264"})
_ALLOWED_ENCODERS = frozenset({"auto", "vaapi", "nvenc", "cpu"})

_DISCOVERY_TTL_SEC = 15.0
_DISCOVERY_LOCK = threading.Lock()
_V4L2_CACHE: tuple[float, list[dict[str, str]]] | None = None
_AUDIO_CACHE: tuple[float, list[dict[str, str]]] | None = None


def _validate_audio_source(audio: str) -> str:
    cleaned = (audio or "none").strip()
    if not cleaned or cleaned.lower() == "none":
        return "none"
    if cleaned.startswith("-") or not _AUDIO_SRC_RE.match(cleaned):
        raise ValueError(f"Invalid audio source '{audio}'.")
    return cleaned


def list_audio_sources_data(*, force_refresh: bool = False) -> list[dict[str, str]]:
    """List PipeWire/PulseAudio microphone & HDMI audio inputs for USB capture (cached 15s)."""
    global _AUDIO_CACHE
    now = time.monotonic()
    with _DISCOVERY_LOCK:
        if not force_refresh and _AUDIO_CACHE is not None and (now - _AUDIO_CACHE[0]) < _DISCOVERY_TTL_SEC:
            return [dict(item) for item in _AUDIO_CACHE[1]]

    out: list[dict[str, str]] = [
        {"id": "default", "name": "Default Mic (PipeWire)"},
        {"id": "none", "name": "None (video only)"},
    ]
    pactl = shutil.which("pactl")
    if pactl:
        try:
            res = subprocess.run(
                [pactl, "list", "short", "sources"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if res.returncode == 0 and res.stdout:
                for line in res.stdout.splitlines():
                    parts = line.split("\t")
                    if len(parts) < 2:
                        continue
                    src_name = parts[1].strip()
                    if not src_name or src_name.endswith(".monitor"):
                        continue
                    if _AUDIO_SRC_RE.match(src_name):
                        short = src_name.replace("alsa_input.", "").replace("effect_output.", "")
                        out.append({"id": src_name, "name": short[:56]})
        except (OSError, subprocess.TimeoutExpired):
            pass

    with _DISCOVERY_LOCK:
        _AUDIO_CACHE = (time.monotonic(), [dict(item) for item in out])
    return out


def _validate_v4l2_device(device: str) -> str:
    cleaned = (device or "").strip()
    if not _DEV_VIDEO_RE.match(cleaned):
        raise ValueError(f"Invalid V4L2 device '{device}'. Expected format like '/dev/video0'.")
    return cleaned


def _validate_size(size: str) -> str:
    cleaned = (size or "").strip().lower()
    m = _SIZE_RE.match(cleaned)
    if not m:
        raise ValueError(f"Invalid resolution '{size}'. Expected WxH (e.g. '1920x1080' or '1280x720').")
    w, h = int(m.group(1)), int(m.group(2))
    if w < 160 or w > 7680 or h < 120 or h > 4320:
        raise ValueError(f"Resolution '{size}' out of supported range (160x120 to 7680x4320).")
    return f"{w}x{h}"


def _validate_bitrate(bitrate: str) -> str:
    cleaned = (bitrate or "").strip()
    m = _BITRATE_RE.match(cleaned)
    if not m:
        raise ValueError(f"Invalid bitrate '{bitrate}'. Expected e.g. '6000k' or '4M'.")
    val = int(m.group(1))
    unit = m.group(2).lower()
    bps = val * (1_000_000 if unit == "m" else 1_000 if unit == "k" else 1)
    if bps < 100_000 or bps > 200_000_000:
        raise ValueError(f"Bitrate '{bitrate}' out of supported range (100k to 200M).")
    return cleaned


def _validate_input_format(input_format: str) -> str:
    cleaned = (input_format or "mjpeg").strip().lower()
    if cleaned not in _ALLOWED_INPUT_FORMATS:
        raise ValueError(
            f"Invalid input format '{input_format}'. Allowed: {', '.join(sorted(_ALLOWED_INPUT_FORMATS))}."
        )
    return cleaned


def _validate_encoder(encoder: str) -> str:
    cleaned = (encoder or "auto").strip().lower()
    if cleaned not in _ALLOWED_ENCODERS:
        raise ValueError(
            f"Invalid encoder '{encoder}'. Allowed: {', '.join(sorted(_ALLOWED_ENCODERS))}."
        )
    return cleaned


def _is_video_capture_node(dev_path: str) -> bool:
    """Return True if `dev_path` supports V4L2 Video Capture (filters out metadata-only nodes)."""
    v4l2 = shutil.which("v4l2-ctl")
    if v4l2:
        try:
            res = subprocess.run(
                [v4l2, "-d", dev_path, "--all"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if res.returncode == 0 and res.stdout:
                m = re.search(r"Device Caps\s*:\s*0x[0-9a-fA-F]+\n((?:\s+.*\n)+)", res.stdout)
                if m:
                    return "Video Capture" in m.group(1)
                return "Video Capture" in res.stdout
        except (OSError, subprocess.TimeoutExpired):
            pass

    # Fallback without v4l2-ctl: sysfs `index` == 0 is typically the primary capture node
    idx_file = Path("/sys/class/video4linux") / Path(dev_path).name / "index"
    if idx_file.is_file():
        try:
            return idx_file.read_text(encoding="utf-8", errors="replace").strip() == "0"
        except OSError:
            pass
    return True


def list_v4l2_devices_data(*, force_refresh: bool = False) -> list[dict[str, str]]:
    """Discover local Linux V4L2 USB webcams and HDMI capture devices (cached 15s)."""
    global _V4L2_CACHE
    if not sys.platform.startswith("linux"):
        return []

    now = time.monotonic()
    with _DISCOVERY_LOCK:
        if not force_refresh and _V4L2_CACHE is not None and (now - _V4L2_CACHE[0]) < _DISCOVERY_TTL_SEC:
            return [dict(item) for item in _V4L2_CACHE[1]]

    sys_v4l = Path("/sys/class/video4linux")
    if not sys_v4l.is_dir():
        return []

    devices: list[dict[str, str]] = []
    entries = sorted(
        (p for p in sys_v4l.iterdir() if p.name.startswith("video")),
        key=lambda p: int(p.name[5:]) if p.name[5:].isdigit() else 9999,
    )
    for entry in entries:
        dev_path = f"/dev/{entry.name}"
        if not Path(dev_path).exists():
            continue
        if not _is_video_capture_node(dev_path):
            continue
        name_file = entry / "name"
        label = entry.name
        if name_file.is_file():
            try:
                raw_name = name_file.read_text(encoding="utf-8", errors="replace").strip()
                if raw_name:
                    label = raw_name
            except OSError:
                pass
        devices.append({"device": dev_path, "name": label})

    with _DISCOVERY_LOCK:
        _V4L2_CACHE = (time.monotonic(), [dict(item) for item in devices])
    return devices


def _detect_vaapi_render_node() -> str | None:
    dri = Path("/dev/dri")
    if not dri.is_dir():
        return None
    for node in sorted(dri.glob("renderD*")):
        if node.exists():
            return str(node)
    return None


def _resolve_usb_encoder(requested: str, ffmpeg_bin: str = "ffmpeg") -> str:
    """Resolve `auto` into `vaapi`, `nvenc`, or `cpu` based on verified host capabilities."""
    req = (requested or "auto").strip().lower()
    if req in {"vaapi", "nvenc", "cpu"}:
        return req

    encs = get_ffmpeg_encoders(ffmpeg_bin)
    if sys.platform.startswith("linux") and "h264_vaapi" in encs and _detect_vaapi_render_node():
        return "vaapi"
    if "h264_nvenc" in encs and shutil.which("nvidia-smi"):
        return "nvenc"
    return "cpu"


def _build_usb_ffmpeg_cmd(
    ffmpeg_bin: str,
    device: str,
    stream: str,
    *,
    size: str = "1920x1080",
    fps: int = 30,
    input_format: str = "mjpeg",
    encoder: str = "auto",
    bitrate: str = "6000k",
    audio: str = "none",
) -> tuple[list[str], str]:
    """Build FFmpeg command pushing a V4L2 USB/HDMI device (with optional PipeWire/Pulse audio) into MediaMTX."""
    chosen_enc = _resolve_usb_encoder(encoder, ffmpeg_bin=ffmpeg_bin)
    gop = max(15, int(fps) * 2)
    clean_audio = _validate_audio_source(audio)

    pre_input: list[str] = [ffmpeg_bin, "-hide_banner", "-loglevel", "warning"]
    if chosen_enc == "vaapi":
        render_node = _detect_vaapi_render_node() or "/dev/dri/renderD128"
        pre_input.extend(["-vaapi_device", render_node])

    in_args: list[str] = ["-f", "v4l2", "-thread_queue_size", "512"]
    fmt = (input_format or "mjpeg").strip().lower()
    if fmt in {"mjpeg", "yuyv422", "nv12", "h264"}:
        in_args.extend(["-input_format", fmt])
    elif fmt == "yuyv":
        in_args.extend(["-input_format", "yuyv422"])
    in_args.extend(["-framerate", str(fps), "-video_size", size, "-i", device])

    if clean_audio != "none":
        in_args.extend(["-f", "pulse", "-thread_queue_size", "512", "-i", clean_audio])

    if chosen_enc == "vaapi":
        enc_args = [
            "-vf",
            "format=nv12,hwupload",
            "-c:v",
            "h264_vaapi",
            "-b:v",
            bitrate,
            "-bf",
            "0",
            "-g",
            str(gop),
        ]
    elif chosen_enc == "nvenc":
        enc_args = [
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p4",
            "-tune",
            "ll",
            "-b:v",
            bitrate,
            "-bf",
            "0",
            "-g",
            str(gop),
        ]
    else:
        base_v = select_h264_video_args(ffmpeg_bin)
        extra = ["-tune", "zerolatency"] if "libx264" in base_v else []
        enc_args = [
            "-pix_fmt",
            "yuv420p",
            *base_v,
            *extra,
            "-b:v",
            bitrate,
            "-bf",
            "0",
            "-g",
            str(gop),
        ]

    if clean_audio != "none":
        encs = get_ffmpeg_encoders(ffmpeg_bin)
        audio_out = (
            ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "libopus", "-b:a", "128k", "-ar", "48000"]
            if "libopus" in encs
            else ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "128k", "-ar", "48000"]
        )
    else:
        audio_out = ["-an"]

    out_args = [
        *audio_out,
        "-f",
        "rtsp",
        "-rtsp_transport",
        "tcp",
        f"rtsp://127.0.0.1:8554/{stream}",
    ]
    return [*pre_input, *in_args, *enc_args, *out_args], chosen_enc


def _load_usb_sources(usb_file: Path | None = None) -> dict[str, dict[str, Any]]:
    data = _load_json_dict(usb_file or USB_FILE)
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}


def _save_usb_sources(sources: dict[str, dict[str, Any]], usb_file: Path | None = None) -> None:
    atomic_write_private_text(usb_file or USB_FILE, json.dumps(sources, indent=2, ensure_ascii=False) + "\n")


def get_usb_sources_data(usb_file: Path | None = None) -> list[dict[str, Any]]:
    """Return configured USB/HDMI capture feeds with live running status (read-only)."""
    sources = _load_usb_sources(usb_file=usb_file)
    out: list[dict[str, Any]] = []
    for name, cfg in sorted(sources.items()):
        pid = cfg.get("pid")
        proc_start = cfg.get("proc_starttime") if isinstance(cfg.get("proc_starttime"), int) else None
        running = _pid_alive(pid, expected_comm="ffmpeg", expected_starttime=proc_start)
        out.append(
            {
                "name": name,
                "device": str(cfg.get("device", "/dev/video0")),
                "size": str(cfg.get("size", "1920x1080")),
                "fps": int(cfg.get("fps", 30)),
                "input_format": str(cfg.get("input_format", "mjpeg")),
                "encoder": str(cfg.get("encoder", "auto")),
                "encoder_active": str(cfg.get("encoder_active", "")) if running else "",
                "bitrate": str(cfg.get("bitrate", "6000k")),
                "audio": str(cfg.get("audio", "none")),
                "running": running,
                "pid": int(pid) if (running and isinstance(pid, int)) else None,
            }
        )
    return out


def hub_add_usb(
    name: str,
    device: str,
    *,
    size: str = "1920x1080",
    fps: int = 30,
    input_format: str = "mjpeg",
    encoder: str = "auto",
    bitrate: str = "6000k",
    audio: str = "none",
    start_now: bool = False,
    usb_file: Path | None = None,
) -> int:
    """Save a V4L2 USB webcam or HDMI capture card feed (optionally starting capture immediately)."""
    if not sys.platform.startswith("linux"):
        print("ERROR: Direct V4L2 USB/HDMI capture is currently supported on Linux only.", file=sys.stderr)
        return 1
    try:
        clean_name = _validate_stream_name(name)
        clean_dev = _validate_v4l2_device(device)
        clean_size = _validate_size(size)
        clean_br = _validate_bitrate(bitrate)
        clean_audio = _validate_audio_source(audio)
        clean_fmt = _validate_input_format(input_format)
        clean_enc = _validate_encoder(encoder)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if fps < 5 or fps > 120:
        print("ERROR: --fps must be between 5 and 120.", file=sys.stderr)
        return 1

    sources = _load_usb_sources(usb_file=usb_file)
    prev = sources.get(clean_name, {})
    prev_pid = prev.get("pid")
    prev_start = prev.get("proc_starttime") if isinstance(prev.get("proc_starttime"), int) else None
    if _pid_alive(prev_pid, expected_comm="ffmpeg", expected_starttime=prev_start):
        stopped = terminate_pid_gracefully(
            int(prev_pid),
            expected_comm="ffmpeg",
            expected_starttime=prev_start,
            pgid=True,
            timeout=2.0,
        )
        if not stopped:
            print(f"ERROR: Failed to stop existing USB capture '{clean_name}' (PID {prev_pid}).", file=sys.stderr)
            return 1

    target_path = usb_file or USB_FILE

    def _mutate_add(data: dict[str, Any]) -> None:
        data[clean_name] = {
            "device": clean_dev,
            "size": clean_size,
            "fps": int(fps),
            "input_format": clean_fmt,
            "encoder": clean_enc,
            "bitrate": clean_br,
            "audio": clean_audio,
            "pid": None,
            "proc_starttime": None,
            "encoder_active": "",
        }

    update_json_dict(target_path, _mutate_add)
    print(f"USB/HDMI capture '{clean_name}' saved ({clean_dev} @ {clean_size} {fps}fps, encoder={clean_enc}).")
    if start_now:
        return hub_usb_start(clean_name, usb_file=usb_file)
    print(f"  Start it with: trilby hub usb start {clean_name}")
    return 0


def hub_usb_start(name: str, usb_file: Path | None = None) -> int:
    """Start pushing a saved USB/HDMI capture feed into local MediaMTX (`rtsp://127.0.0.1:8554/<name>`)."""
    if not sys.platform.startswith("linux"):
        print("ERROR: Direct V4L2 USB/HDMI capture is currently supported on Linux only.", file=sys.stderr)
        return 1
    try:
        clean_name = _validate_stream_name(name)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    sources = _load_usb_sources(usb_file=usb_file)
    cfg = sources.get(clean_name)
    if not cfg:
        print(f"ERROR: USB source '{clean_name}' not found. Add it with `trilby hub add-usb`.", file=sys.stderr)
        return 1

    proc_start = cfg.get("proc_starttime") if isinstance(cfg.get("proc_starttime"), int) else None
    if _pid_alive(cfg.get("pid"), expected_comm="ffmpeg", expected_starttime=proc_start):
        print(f"USB capture '{clean_name}' is already running (PID {cfg['pid']}).")
        return 0

    try:
        device = _validate_v4l2_device(str(cfg.get("device", "")))
        clean_size = _validate_size(str(cfg.get("size", "1920x1080")))
        clean_fps = int(cfg.get("fps", 30))
        if clean_fps < 5 or clean_fps > 120:
            raise ValueError("fps must be between 5 and 120.")
        clean_fmt = _validate_input_format(str(cfg.get("input_format", "mjpeg")))
        clean_enc = _validate_encoder(str(cfg.get("encoder", "auto")))
        clean_br = _validate_bitrate(str(cfg.get("bitrate", "6000k")))
        clean_audio = _validate_audio_source(str(cfg.get("audio", "none")))
    except (ValueError, TypeError) as exc:
        print(f"ERROR: Invalid stored USB config for '{clean_name}': {exc}", file=sys.stderr)
        return 1

    if not Path(device).exists():
        print(f"ERROR: Device '{device}' is not connected.", file=sys.stderr)
        return 1

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        print("ERROR: 'ffmpeg' is not installed.", file=sys.stderr)
        return 1

    cmd, chosen_enc = _build_usb_ffmpeg_cmd(
        ffmpeg_bin,
        device,
        clean_name,
        size=clean_size,
        fps=clean_fps,
        input_format=clean_fmt,
        encoder=clean_enc,
        bitrate=clean_br,
        audio=clean_audio,
    )
    log_file = USB_LOG_DIR / f"{clean_name}.log"
    with open_private_log(log_file) as lf:
        lf.write(f"\n[trilby-usb] {time.strftime('%Y-%m-%d %H:%M:%S')} starting ({chosen_enc}): {' '.join(cmd)}\n".encode("utf-8"))
        lf.flush()
        proc = subprocess.Popen(cmd, stdout=lf, stderr=lf, start_new_session=True)

    time.sleep(0.55)
    if proc.poll() is not None:
        reap_children(proc.pid)
        print(
            f"ERROR: USB capture '{clean_name}' exited immediately (code {proc.returncode}). "
            f"Check that Trilby Hub is ONLINE and the device supports {clean_size}@{clean_fps} ({clean_fmt}). "
            f"Log: {log_file}",
            file=sys.stderr,
        )
        return 1

    new_start = _proc_start_time(proc.pid)
    target_path = usb_file or USB_FILE

    def _mutate_start(data: dict[str, Any]) -> None:
        entry = data.get(clean_name)
        if isinstance(entry, dict):
            entry["pid"] = proc.pid
            entry["proc_starttime"] = new_start
            entry["encoder_active"] = chosen_enc

    update_json_dict(target_path, _mutate_start)
    print(f"USB capture '{clean_name}' LIVE ({chosen_enc}, PID {proc.pid}) -> rtsp://127.0.0.1:8554/{clean_name}")
    return 0


def hub_usb_stop(name: str, usb_file: Path | None = None) -> int:
    """Stop a running USB/HDMI capture process cleanly."""
    try:
        clean_name = _validate_stream_name(name)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    sources = _load_usb_sources(usb_file=usb_file)
    cfg = sources.get(clean_name)
    if not cfg:
        print(f"ERROR: USB source '{clean_name}' not found.", file=sys.stderr)
        return 1

    pid = cfg.get("pid")
    proc_start = cfg.get("proc_starttime") if isinstance(cfg.get("proc_starttime"), int) else None
    if _pid_alive(pid, expected_comm="ffmpeg", expected_starttime=proc_start):
        stopped = terminate_pid_gracefully(
            int(pid),
            expected_comm="ffmpeg",
            expected_starttime=proc_start,
            pgid=True,
            timeout=2.0,
        )
        if not stopped:
            print(f"ERROR: USB capture '{clean_name}' (PID {pid}) did not terminate.", file=sys.stderr)
            return 1
        print(f"Stopped USB capture '{clean_name}' (PID {pid}).")
    else:
        print(f"USB capture '{clean_name}' was already stopped.")

    target_path = usb_file or USB_FILE

    def _mutate_stop(data: dict[str, Any]) -> None:
        entry = data.get(clean_name)
        if isinstance(entry, dict):
            entry["pid"] = None
            entry["proc_starttime"] = None
            entry["encoder_active"] = ""

    update_json_dict(target_path, _mutate_stop)
    return 0


def hub_usb_remove(name: str, usb_file: Path | None = None) -> int:
    """Stop (if running) and remove a configured USB/HDMI capture feed."""
    try:
        clean_name = _validate_stream_name(name)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    sources = _load_usb_sources(usb_file=usb_file)
    if clean_name not in sources:
        print(f"ERROR: USB source '{clean_name}' not found.", file=sys.stderr)
        return 1

    rc = hub_usb_stop(clean_name, usb_file=usb_file)
    if rc != 0:
        return rc
    target_path = usb_file or USB_FILE

    def _mutate_remove(data: dict[str, Any]) -> None:
        data.pop(clean_name, None)

    update_json_dict(target_path, _mutate_remove)
    print(f"Removed USB capture '{clean_name}'.")
    return 0


def hub_usb_list(as_json: bool = False, usb_file: Path | None = None) -> int:
    """List detected V4L2 devices and configured USB/HDMI capture feeds."""
    detected = list_v4l2_devices_data()
    configured = get_usb_sources_data(usb_file=usb_file)
    if as_json:
        print(json.dumps({"detected": detected, "sources": configured}, indent=2, ensure_ascii=False))
        return 0

    print("Detected V4L2 USB/HDMI Video Devices:")
    if not detected:
        print("  (none detected)")
    else:
        for d in detected:
            print(f"  {d['device']}  —  {d['name']}")

    print("\nConfigured Trilby Hub USB/HDMI Feeds:")
    if not configured:
        print("  (none configured yet — add with: trilby hub add-usb cam_usb /dev/video0 --start)")
    else:
        for s in configured:
            state = f"LIVE ({s['encoder_active']}, PID {s['pid']})" if s["running"] else "STOPPED"
            print(f"  {s['name']:<16} {state:<26} {s['device']} ({s['size']}@{s['fps']} {s['input_format']})")
    return 0
