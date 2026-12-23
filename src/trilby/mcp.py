"""Zero-dependency MCP (Model Context Protocol) server over stdio for Trilby.

Implements JSON-RPC 2.0 over stdin/stdout (newline-delimited JSON) exposing
Trilby's audiovisual tools to any MCP-compatible AI agent (Antigravity, Claude,
Codex/ChatGPT, OpenCode, Cursor, etc.).
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
from typing import Any

from trilby import __version__
from trilby.audio import run_audio
from trilby.check import run_check
from trilby.clip import run_clip
from trilby.extract import run_extract
from trilby.hub import (
    get_hub_status_data,
    get_markers_data,
    get_usb_sources_data,
    hub_add_camera,
    hub_add_marker,
    hub_add_usb,
    hub_clear_markers,
    hub_record,
    hub_relay_add,
    hub_relay_list,
    hub_relay_remove,
    hub_relay_start,
    hub_relay_stop,
    hub_remove_camera,
    hub_remove_marker,
    hub_render_marker,
    hub_transcribe_marker,
    hub_usb_remove,
    hub_usb_start,
    hub_usb_stop,
    list_v4l2_devices_data,
)
from trilby.hub.usb_capture import list_audio_sources_data
from trilby.mic import mic_status
from trilby.transcribe import run_transcribe

PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26")


class _InvalidParamsError(Exception):
    """Raised when MCP JSON-RPC parameters fail type or presence validation (-32602)."""


def _req_str(args: dict[str, Any], key: str) -> str:
    val = args.get(key)
    if not isinstance(val, str) or not val.strip():
        raise _InvalidParamsError(f"Parameter '{key}' must be a non-empty string.")
    return val


def _opt_str(args: dict[str, Any], key: str, default: str | None = None) -> str | None:
    val = args.get(key)
    if val is None:
        return default
    if not isinstance(val, str):
        raise _InvalidParamsError(f"Parameter '{key}' must be a string.")
    return val


def _opt_int(args: dict[str, Any], key: str, default: int) -> int:
    val = args.get(key)
    if val is None:
        return default
    if isinstance(val, bool) or not isinstance(val, int):
        raise _InvalidParamsError(f"Parameter '{key}' must be an integer.")
    return val


def _opt_float(args: dict[str, Any], key: str) -> float | None:
    val = args.get(key)
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise _InvalidParamsError(f"Parameter '{key}' must be a number.")
    return float(val)


def _opt_bool(args: dict[str, Any], key: str, default: bool = False, required: bool = False) -> bool:
    val = args.get(key)
    if val is None:
        if required:
            raise _InvalidParamsError(f"Parameter '{key}' is required and must be a boolean.")
        return default
    if not isinstance(val, bool):
        raise _InvalidParamsError(f"Parameter '{key}' must be a boolean.")
    return val

TOOLS: list[dict[str, Any]] = [
    {
        "name": "trilby_check",
        "description": (
            "Run read-only audiovisual and broadcast diagnostics on this Linux host "
            "(Fedora/RPM, Wayland, PipeWire rate/quantum, per-DRM-node VA-API GPU encoding, "
            "FFmpeg encoders, V4L2 cameras, RPM/Flatpak duplicates, MediaMTX/Restreamer/SRS, "
            "Drift/MLT/MCP runtime). Returns structured JSON."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_transcribe",
        "description": (
            "Transcribe an audio or video file locally using faster-whisper with word-level "
            "timestamps. By default writes <input>.json and animated word-highlight <input>.ass "
            "(5 words/block) alongside the input file. Passing an existing .json regenerates .ass "
            "instantly without re-running Whisper. Always ask user confirmation before setting burn=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_file": {"type": "string", "description": "Absolute path to audio/video file or existing .json."},
                "lang": {"type": "string", "default": "es", "description": "ISO language code (es, en, pt, etc.)."},
                "model": {
                    "type": "string",
                    "default": "small",
                    "description": "Whisper model: tiny, base, small, medium, turbo, large-v3.",
                },
                "max_words": {"type": "integer", "default": 5, "description": "Max words per block in .ass."},
                "srt_path": {"type": "string", "description": "Optional path to also write static .srt subtitles."},
                "burn": {
                    "type": "boolean",
                    "default": False,
                    "description": "If true, burn .ass subtitles into <video>_subs.mp4. Require user confirmation first.",
                },
            },
            "required": ["input_file"],
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_audio",
        "description": (
            "Clean voice background noise locally using DeepFilterNet (native Rust binary) and "
            "apply an FFmpeg broadcast tone preset ('raw', 'natural' default, 'warm', 'radio', or "
            "'compare' to render all 4). Outputs alongside input file unless output_path is set."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_file": {"type": "string", "description": "Absolute path to audio or video file."},
                "tone": {
                    "type": "string",
                    "enum": ["raw", "natural", "warm", "radio", "compare"],
                    "default": "natural",
                    "description": "Tone preset to apply.",
                },
                "output_path": {"type": "string", "description": "Optional custom output file path."},
                "start": {"type": "string", "description": "Optional start offset in seconds (e.g. '0')."},
                "duration": {"type": "string", "description": "Optional clip duration in seconds (e.g. '15')."},
                "atten_lim": {"type": "integer", "default": 85, "description": "DeepFilterNet attenuation limit in dB."},
                "keep_video": {
                    "type": "boolean",
                    "default": False,
                    "description": "For video inputs, remux cleaned audio back into an MP4.",
                },
            },
            "required": ["input_file"],
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_extract",
        "description": (
            "Extract a clean 48 kHz audio track from any video file into wav, mp3, opus, or flac."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_file": {"type": "string", "description": "Absolute path to input video file."},
                "format": {
                    "type": "string",
                    "enum": ["wav", "mp3", "opus", "flac"],
                    "default": "wav",
                    "description": "Output audio format.",
                },
                "output_path": {"type": "string", "description": "Optional custom output path."},
                "start": {"type": "string", "description": "Optional start offset in seconds."},
                "duration": {"type": "string", "description": "Optional clip duration in seconds."},
                "mono": {"type": "boolean", "default": False, "description": "Downmix audio to mono."},
            },
            "required": ["input_file"],
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_mic_status",
        "description": (
            "Check installation and live PipeWire status of the 'Trilby Clean Mic' virtual microphone."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_hub_status",
        "description": (
            "Query Trilby Hub (MediaMTX REST API :9997) and return JSON with online state, "
            "LAN/Tailscale IPs, fMP4 segment_duration, active streams (LIVE/IDLE), configured IP cameras, "
            "configured RTMP multistream relays, received bytes, readers, and recording state."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_hub_record",
        "description": (
            "Toggle native fMP4 recording on or off for a MediaMTX stream path via REST API :9997."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "stream": {"type": "string", "description": "Stream path name (e.g. 'cam1', 'vivo')."},
                "enabled": {"type": "boolean", "description": "True to start recording, false to stop."},
            },
            "required": ["stream", "enabled"],
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_hub_add_camera",
        "description": (
            "Register an IP camera or pull source (RTSP, SRT, RTMP, HTTP) in Trilby Hub "
            "with configurable disk retention and hot-load it into MediaMTX."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Camera path name (e.g. 'cam_patio')."},
                "source": {"type": "string", "description": "RTSP/SRT/RTMP/HTTP source URL."},
                "retention": {
                    "type": "string",
                    "default": "0s",
                    "description": "Disk retention duration (e.g. '24h', '7d', or '0s' to keep forever).",
                },
                "record": {"type": "boolean", "default": False, "description": "Continuously record in fMP4."},
                "on_demand": {
                    "type": "boolean",
                    "default": True,
                    "description": "Pull stream only when viewers are connected (ignored when record=true).",
                },
            },
            "required": ["name", "source"],
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_hub_remove_camera",
        "description": "Remove a configured IP camera from Trilby Hub and unload it from MediaMTX.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Camera path name to remove."},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_hub_relay",
        "description": (
            "Manage RTMP multistreaming destinations (YouTube, Twitch, Cloudflare Stream, Kick) "
            "from Trilby Hub using ffmpeg -c:v copy. Always ask user confirmation before starting a live broadcast."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["add", "start", "stop", "remove", "list"],
                    "description": "Relay action to perform.",
                },
                "name": {"type": "string", "description": "Destination label (required except for 'list')."},
                "stream": {"type": "string", "description": "Source Hub stream name (for 'add', e.g. 'cam1')."},
                "url": {"type": "string", "description": "RTMP URL with stream key (for 'add')."},
                "audio_copy": {"type": "boolean", "default": False, "description": "Copy audio instead of AAC encode."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_clip",
        "description": (
            "Cut a segment and render a 1080x1920 (9:16) vertical clip for Shorts/Reels/TikTok "
            "using FFmpeg ('crop' or 'blur' layout), with optional DeepFilterNet audio cleanup "
            "and vertical safe-zone animated .ass subtitles. Always ask user confirmation before rendering."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_file": {"type": "string", "description": "Absolute path to input video."},
                "start": {"type": "string", "description": "Start offset in seconds (e.g. '120')."},
                "duration": {"type": "string", "description": "Duration in seconds (e.g. '35')."},
                "layout": {"type": "string", "enum": ["crop", "blur"], "default": "crop"},
                "output_path": {"type": "string", "description": "Optional custom output MP4 path."},
                "subs": {"type": "boolean", "default": False, "description": "Burn vertical animated .ass subtitles."},
                "lang": {"type": "string", "default": "es"},
                "model": {"type": "string", "default": "small"},
                "max_words": {"type": "integer", "default": 3},
                "clean_audio": {"type": "boolean", "default": False},
                "audio_tone": {"type": "string", "enum": ["raw", "natural", "warm", "radio"], "default": "natural"},
                "atten_lim": {
                    "type": "integer",
                    "default": 85,
                    "description": "DeepFilterNet attenuation limit in dB (default: 85; use 10-20 for distant/ambient audio).",
                },
                "sharpen": {
                    "type": "number",
                    "description": "Optional CAS edge sharpening strength 0.0-1.0 (default: 0.35 for crop, 0.0 for blur).",
                },
            },
            "required": ["input_file"],
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_hub_markers",
        "description": (
            "Manage live Cue Markers on Trilby Hub recordings: list markers, drop a new marker with "
            "configurable pre-roll (automatic cross-block fMP4 stitching), render a 9:16 clip from a "
            "marker, transcribe a marker segment, remove a marker, or clear markers. Always ask user "
            "confirmation before running 'render' or 'clear'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "add", "render", "transcribe", "remove", "clear"],
                    "description": "Marker action to perform.",
                },
                "stream": {"type": "string", "description": "Stream name (required for 'add'; optional filter for 'list'/'clear')."},
                "label": {"type": "string", "default": "", "description": "Optional event note/label for 'add'."},
                "pre_roll": {"type": "integer", "default": 15, "description": "Seconds before marker to start clip (for 'add')."},
                "duration": {"type": "integer", "default": 30, "description": "Clip length in seconds (for 'add')."},
                "marker_id": {"type": "string", "description": "Marker ID (required for 'render', 'transcribe', 'remove')."},
                "layout": {"type": "string", "enum": ["crop", "blur"], "default": "crop"},
                "subs": {"type": "boolean", "default": False, "description": "Burn vertical animated .ass subtitles (for 'render')."},
                "clean_audio": {"type": "boolean", "default": False, "description": "Apply DeepFilterNet audio cleanup (for 'render')."},
                "lang": {"type": "string", "default": "es", "description": "ISO language code (for 'transcribe')."},
                "model": {"type": "string", "default": "small", "description": "Whisper model (for 'transcribe')."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    {
        "name": "trilby_hub_usb",
        "description": (
            "Manage direct Linux V4L2 USB webcam & HDMI-to-USB capture feeds pushed into Trilby Hub "
            "(VA-API/NVENC/CPU + optional PipeWire audio): list detected devices & configured feeds, "
            "add a feed, start, stop, or remove it. Always ask user confirmation before starting capture."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "add", "start", "stop", "remove"],
                    "description": "USB capture action to perform.",
                },
                "name": {"type": "string", "description": "Stream name (required for add/start/stop/remove)."},
                "device": {"type": "string", "description": "V4L2 device path e.g. '/dev/video0' (required for 'add')."},
                "size": {"type": "string", "default": "1920x1080", "description": "Capture resolution WxH (for 'add')."},
                "fps": {"type": "integer", "default": 30, "description": "Frames per second 5-120 (for 'add')."},
                "input_format": {"type": "string", "enum": ["mjpeg", "yuyv422", "yuyv", "nv12", "h264"], "default": "mjpeg"},
                "encoder": {"type": "string", "enum": ["auto", "vaapi", "nvenc", "cpu"], "default": "auto"},
                "bitrate": {"type": "string", "default": "6000k", "description": "Target video bitrate e.g. '6000k' (for 'add')."},
                "audio": {"type": "string", "default": "none", "description": "PipeWire audio source ('none', 'default', or source name)."},
                "start_now": {"type": "boolean", "default": False, "description": "Start capturing immediately after 'add'."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
]


_TOOLS_BY_NAME: dict[str, dict[str, Any]] = {t["name"]: t for t in TOOLS}


def _validate_tool_schema(name: str, arguments: dict[str, Any]) -> None:
    """Enforce `additionalProperties: False` and `enum` constraints from `TOOLS` inputSchema."""
    tool = _TOOLS_BY_NAME.get(name)
    if not tool:
        return
    schema = tool.get("inputSchema") or {}
    props = schema.get("properties") or {}
    if schema.get("additionalProperties") is False:
        unknown = sorted(set(arguments.keys()) - set(props.keys()))
        if unknown:
            raise _InvalidParamsError(f"Unknown parameter(s) for '{name}': {', '.join(unknown)}.")
    for key, val in arguments.items():
        if val is None:
            continue
        prop_schema = props.get(key) or {}
        enum_vals = prop_schema.get("enum")
        if enum_vals is not None and val not in enum_vals:
            raise _InvalidParamsError(f"Parameter '{key}' must be one of {enum_vals}, got {val!r}.")


def _capture_call(fn, *args: Any, **kwargs: Any) -> tuple[int, str]:
    """Run a Trilby command while capturing stdout/stderr so MCP stdio stays clean."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fn(*args, **kwargs)
    return int(rc), buf.getvalue().strip()


def _capture_tuple_call(fn, *args: Any, **kwargs: Any) -> tuple[int, Any, str]:
    """Run a Trilby helper returning `(rc, payload)` while capturing stdout/stderr."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc, payload = fn(*args, **kwargs)
    return int(rc), payload, buf.getvalue().strip()


def _execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "trilby_check":
        results = run_check()
        payload = {
            "version": __version__,
            "checks": [r.to_dict() for r in results],
        }
        return {
            "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
            "isError": False,
        }

    if name == "trilby_transcribe":
        input_file = _req_str(arguments, "input_file")
        burn_flag = "__AUTO__" if _opt_bool(arguments, "burn", False) else None
        rc, output = _capture_call(
            run_transcribe,
            input_file=input_file,
            lang=_opt_str(arguments, "lang", "es") or "es",
            model=_opt_str(arguments, "model", "small") or "small",
            srt_path=_opt_str(arguments, "srt_path"),
            max_words=_opt_int(arguments, "max_words", 5),
            burn=burn_flag,
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_audio":
        rc, output = _capture_call(
            run_audio,
            input_file=_req_str(arguments, "input_file"),
            tone=_opt_str(arguments, "tone", "natural") or "natural",
            output_path=_opt_str(arguments, "output_path"),
            start=_opt_str(arguments, "start"),
            duration=_opt_str(arguments, "duration"),
            atten_lim=_opt_int(arguments, "atten_lim", 85),
            keep_video=_opt_bool(arguments, "keep_video", False),
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_extract":
        rc, output = _capture_call(
            run_extract,
            input_file=_req_str(arguments, "input_file"),
            fmt=_opt_str(arguments, "format", "wav") or "wav",
            output_path=_opt_str(arguments, "output_path"),
            start=_opt_str(arguments, "start"),
            duration=_opt_str(arguments, "duration"),
            mono=_opt_bool(arguments, "mono", False),
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_mic_status":
        rc, output = _capture_call(mic_status)
        return {
            "content": [{"type": "text", "text": output or "OK"}],
            "isError": rc != 0,
        }

    if name == "trilby_hub_status":
        data = get_hub_status_data()
        return {
            "content": [{"type": "text", "text": json.dumps(data, indent=2, ensure_ascii=False)}],
            "isError": False,
        }

    if name == "trilby_hub_record":
        stream = _req_str(arguments, "stream")
        enabled = _opt_bool(arguments, "enabled", required=True)
        rc, output = _capture_call(
            hub_record,
            stream,
            "on" if enabled else "off",
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_hub_add_camera":
        rc, output = _capture_call(
            hub_add_camera,
            name=_req_str(arguments, "name"),
            source=_req_str(arguments, "source"),
            retention=_opt_str(arguments, "retention", "0s") or "0s",
            record=_opt_bool(arguments, "record", False),
            on_demand=_opt_bool(arguments, "on_demand", True),
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_hub_remove_camera":
        rc, output = _capture_call(
            hub_remove_camera,
            name=_req_str(arguments, "name"),
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_hub_relay":
        action = _req_str(arguments, "action")
        if action == "list":
            rc, output = _capture_call(hub_relay_list, as_json=True)
        elif action == "add":
            rc, output = _capture_call(
                hub_relay_add,
                name=_req_str(arguments, "name"),
                stream=_opt_str(arguments, "stream", "cam1") or "cam1",
                url=_req_str(arguments, "url"),
                audio_copy=_opt_bool(arguments, "audio_copy", False),
            )
        elif action == "start":
            rc, output = _capture_call(hub_relay_start, name=_req_str(arguments, "name"))
        elif action == "stop":
            rc, output = _capture_call(hub_relay_stop, name=_req_str(arguments, "name"))
        elif action == "remove":
            rc, output = _capture_call(hub_relay_remove, name=_req_str(arguments, "name"))
        else:
            return {"content": [{"type": "text", "text": f"Unknown relay action: {action}"}], "isError": True}
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_clip":
        rc, output = _capture_call(
            run_clip,
            input_file=_req_str(arguments, "input_file"),
            start=_opt_str(arguments, "start"),
            duration=_opt_str(arguments, "duration"),
            layout=_opt_str(arguments, "layout", "crop") or "crop",
            output_path=_opt_str(arguments, "output_path"),
            subs=_opt_bool(arguments, "subs", False),
            lang=_opt_str(arguments, "lang", "es") or "es",
            model=_opt_str(arguments, "model", "small") or "small",
            max_words=_opt_int(arguments, "max_words", 3),
            clean_audio=_opt_bool(arguments, "clean_audio", False),
            audio_tone=_opt_str(arguments, "audio_tone", "natural") or "natural",
            atten_lim=_opt_int(arguments, "atten_lim", 85),
            sharpen=_opt_float(arguments, "sharpen"),
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_hub_markers":
        action = _req_str(arguments, "action")
        if action == "list":
            data = get_markers_data(stream=_opt_str(arguments, "stream"))
            return {
                "content": [{"type": "text", "text": json.dumps(data, indent=2, ensure_ascii=False)}],
                "isError": False,
            }
        if action == "add":
            rc, entry, output = _capture_tuple_call(
                hub_add_marker,
                stream=_req_str(arguments, "stream"),
                label=_opt_str(arguments, "label", "") or "",
                pre_roll=_opt_int(arguments, "pre_roll", 15),
                duration=_opt_int(arguments, "duration", 30),
            )
            text = json.dumps(entry, indent=2, ensure_ascii=False) if (rc == 0 and entry) else (output or f"Failed (exit {rc})")
            return {"content": [{"type": "text", "text": text}], "isError": rc != 0}
        if action == "render":
            rc, out_file, output = _capture_tuple_call(
                hub_render_marker,
                marker_id=_req_str(arguments, "marker_id"),
                layout=_opt_str(arguments, "layout", "crop") or "crop",
                subs=_opt_bool(arguments, "subs", False),
                clean_audio=_opt_bool(arguments, "clean_audio", False),
            )
            text = json.dumps({"output_file": out_file}, ensure_ascii=False) if (rc == 0 and out_file) else (output or f"Failed (exit {rc})")
            return {"content": [{"type": "text", "text": text}], "isError": rc != 0}
        if action == "transcribe":
            rc, srt_file, output = _capture_tuple_call(
                hub_transcribe_marker,
                marker_id=_req_str(arguments, "marker_id"),
                lang=_opt_str(arguments, "lang", "es") or "es",
                model=_opt_str(arguments, "model", "small") or "small",
            )
            text = json.dumps({"transcript_file": srt_file}, ensure_ascii=False) if (rc == 0 and srt_file) else (output or f"Failed (exit {rc})")
            return {"content": [{"type": "text", "text": text}], "isError": rc != 0}
        if action == "remove":
            rc, output = _capture_call(hub_remove_marker, marker_id=_req_str(arguments, "marker_id"))
            return {"content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }], "isError": rc != 0}
        if action == "clear":
            rc, output = _capture_call(hub_clear_markers, stream=_opt_str(arguments, "stream"))
            return {"content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }], "isError": rc != 0}
        return {"content": [{"type": "text", "text": f"Unknown marker action: {action}"}], "isError": True}

    if name == "trilby_hub_usb":
        action = _req_str(arguments, "action")
        if action == "list":
            payload = {
                "detected": list_v4l2_devices_data(),
                "audio_sources": list_audio_sources_data(),
                "sources": get_usb_sources_data(),
            }
            return {
                "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
                "isError": False,
            }
        if action == "add":
            rc, output = _capture_call(
                hub_add_usb,
                name=_req_str(arguments, "name"),
                device=_req_str(arguments, "device"),
                size=_opt_str(arguments, "size", "1920x1080") or "1920x1080",
                fps=_opt_int(arguments, "fps", 30),
                input_format=_opt_str(arguments, "input_format", "mjpeg") or "mjpeg",
                encoder=_opt_str(arguments, "encoder", "auto") or "auto",
                bitrate=_opt_str(arguments, "bitrate", "6000k") or "6000k",
                audio=_opt_str(arguments, "audio", "none") or "none",
                start_now=_opt_bool(arguments, "start_now", False),
            )
        elif action == "start":
            rc, output = _capture_call(hub_usb_start, name=_req_str(arguments, "name"))
        elif action == "stop":
            rc, output = _capture_call(hub_usb_stop, name=_req_str(arguments, "name"))
        elif action == "remove":
            rc, output = _capture_call(hub_usb_remove, name=_req_str(arguments, "name"))
        else:
            return {"content": [{"type": "text", "text": f"Unknown USB action: {action}"}], "isError": True}
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    return {
        "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
        "isError": True,
    }


def _handle_request(msg: Any) -> dict[str, Any] | None:
    if not isinstance(msg, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request: JSON-RPC message must be an object."},
        }

    req_id = msg.get("id")
    method = msg.get("method")
    if not isinstance(method, str) or not method:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32600, "message": "Invalid Request: missing string 'method'."},
        }

    raw_params = msg.get("params")
    if raw_params is None:
        params: dict[str, Any] = {}
    elif isinstance(raw_params, dict):
        params = raw_params
    else:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32602, "message": "Invalid params: 'params' must be an object."},
        }

    # JSON-RPC notifications have no 'id' and expect no response
    if method.startswith("notifications/"):
        return None

    if method == "initialize":
        client_version = params.get("protocolVersion")
        negotiated = (
            client_version
            if isinstance(client_version, str) and client_version in SUPPORTED_PROTOCOL_VERSIONS
            else PROTOCOL_VERSION
        )
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "trilby", "version": __version__},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or not tool_name:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Invalid params: tool 'name' must be a non-empty string."},
            }
        raw_args = params.get("arguments")
        if raw_args is None:
            arguments: dict[str, Any] = {}
        elif isinstance(raw_args, dict):
            arguments = raw_args
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Invalid params: 'arguments' must be an object."},
            }
        try:
            _validate_tool_schema(tool_name, arguments)
            result = _execute_tool(tool_name, arguments)
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except (_InvalidParamsError, KeyError) as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(exc)},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": str(exc)},
            }

    if req_id is None:
        return None

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio() -> int:
    """Run the MCP JSON-RPC 2.0 server over stdin/stdout with OS fd 1 isolation."""
    out_stream = sys.stdout
    saved_fd1: int | None = None
    rpc_file = None

    # Isolate real OS file descriptor 1 so child subprocesses (ffmpeg, deep-filter, python)
    # cannot write raw logs into the JSON-RPC stdout pipe. Skip when sys.stdout is an
    # in-memory StringIO stream during unit tests.
    try:
        stdout_fd = sys.stdout.fileno()
        stderr_fd = sys.stderr.fileno()
        if stdout_fd == 1:
            sys.stdout.flush()
            saved_fd1 = os.dup(1)
            os.dup2(stderr_fd, 1)
            rpc_file = os.fdopen(saved_fd1, "w", encoding="utf-8", buffering=1)
            out_stream = rpc_file
    except (io.UnsupportedOperation, OSError, AttributeError):
        out_stream = sys.stdout

    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                err = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                out_stream.write(json.dumps(err, ensure_ascii=False) + "\n")
                out_stream.flush()
                continue

            response = _handle_request(msg)
            if response is not None:
                out_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
                out_stream.flush()
    finally:
        if rpc_file is not None and saved_fd1 is not None:
            with contextlib.suppress(OSError):
                rpc_file.flush()
                os.dup2(saved_fd1, 1)  # restore original fd 1 for the caller
                rpc_file.close()

    return 0
