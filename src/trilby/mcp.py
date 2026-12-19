"""Zero-dependency MCP (Model Context Protocol) server over stdio for Trilby.

Implements JSON-RPC 2.0 over stdin/stdout (newline-delimited JSON) exposing
Trilby's audiovisual tools to any MCP-compatible AI agent (Antigravity, Claude,
Codex/ChatGPT, OpenCode, Cursor, etc.).
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from typing import Any

from trilby import __version__
from trilby.audio import run_audio
from trilby.check import run_check
from trilby.clip import run_clip
from trilby.extract import run_extract
from trilby.hub import (
    get_hub_status_data,
    hub_add_camera,
    hub_record,
    hub_relay_add,
    hub_relay_list,
    hub_relay_remove,
    hub_relay_start,
    hub_relay_stop,
    hub_remove_camera,
)
from trilby.mic import mic_status
from trilby.transcribe import run_transcribe

PROTOCOL_VERSION = "2024-11-05"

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
            "LAN/Tailscale IPs, active streams (LIVE/IDLE), protocols, received bytes, readers, and recording state."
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
]


def _capture_call(fn, *args: Any, **kwargs: Any) -> tuple[int, str]:
    """Run a Trilby command while capturing stdout/stderr so MCP stdio stays clean."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fn(*args, **kwargs)
    return int(rc), buf.getvalue().strip()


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
        input_file = str(arguments["input_file"])
        burn_flag = "__AUTO__" if arguments.get("burn") else None
        rc, output = _capture_call(
            run_transcribe,
            input_file=input_file,
            lang=str(arguments.get("lang", "es")),
            model=str(arguments.get("model", "small")),
            srt_path=arguments.get("srt_path"),
            max_words=int(arguments.get("max_words", 5)),
            burn=burn_flag,
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_audio":
        rc, output = _capture_call(
            run_audio,
            input_file=str(arguments["input_file"]),
            tone=str(arguments.get("tone", "natural")),
            output_path=arguments.get("output_path"),
            start=arguments.get("start"),
            duration=arguments.get("duration"),
            atten_lim=int(arguments.get("atten_lim", 85)),
            keep_video=bool(arguments.get("keep_video", False)),
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_extract":
        rc, output = _capture_call(
            run_extract,
            input_file=str(arguments["input_file"]),
            fmt=str(arguments.get("format", "wav")),
            output_path=arguments.get("output_path"),
            start=arguments.get("start"),
            duration=arguments.get("duration"),
            mono=bool(arguments.get("mono", False)),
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
            "isError": not data.get("online", False),
        }

    if name == "trilby_hub_record":
        rc, output = _capture_call(
            hub_record,
            str(arguments["stream"]),
            "on" if arguments["enabled"] else "off",
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_hub_add_camera":
        rc, output = _capture_call(
            hub_add_camera,
            name=str(arguments["name"]),
            source=str(arguments["source"]),
            retention=str(arguments.get("retention", "0s")),
            record=bool(arguments.get("record", False)),
            on_demand=bool(arguments.get("on_demand", True)),
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_hub_remove_camera":
        rc, output = _capture_call(
            hub_remove_camera,
            name=str(arguments["name"]),
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_hub_relay":
        action = str(arguments["action"])
        if action == "list":
            rc, output = _capture_call(hub_relay_list, as_json=True)
        elif action == "add":
            rc, output = _capture_call(
                hub_relay_add,
                name=str(arguments["name"]),
                stream=str(arguments.get("stream", "cam1")),
                url=str(arguments["url"]),
                audio_copy=bool(arguments.get("audio_copy", False)),
            )
        elif action == "start":
            rc, output = _capture_call(hub_relay_start, name=str(arguments["name"]))
        elif action == "stop":
            rc, output = _capture_call(hub_relay_stop, name=str(arguments["name"]))
        elif action == "remove":
            rc, output = _capture_call(hub_relay_remove, name=str(arguments["name"]))
        else:
            return {"content": [{"type": "text", "text": f"Unknown relay action: {action}"}], "isError": True}
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    if name == "trilby_clip":
        rc, output = _capture_call(
            run_clip,
            input_file=str(arguments["input_file"]),
            start=arguments.get("start"),
            duration=arguments.get("duration"),
            layout=str(arguments.get("layout", "crop")),
            output_path=arguments.get("output_path"),
            subs=bool(arguments.get("subs", False)),
            lang=str(arguments.get("lang", "es")),
            model=str(arguments.get("model", "small")),
            max_words=int(arguments.get("max_words", 3)),
            clean_audio=bool(arguments.get("clean_audio", False)),
            audio_tone=str(arguments.get("audio_tone", "natural")),
            atten_lim=int(arguments.get("atten_lim", 85)),
            sharpen=(float(arguments["sharpen"]) if arguments.get("sharpen") is not None else None),
        )
        return {
            "content": [{"type": "text", "text": output or ("OK" if rc == 0 else f"Failed (exit {rc})") }],
            "isError": rc != 0,
        }

    return {
        "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
        "isError": True,
    }


def _handle_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    req_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    # JSON-RPC notifications have no 'id' and expect no response
    if method.startswith("notifications/"):
        return None

    if method == "initialize":
        client_version = params.get("protocolVersion") or PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": client_version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "trilby", "version": __version__},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        arguments = params.get("arguments") or {}
        try:
            result = _execute_tool(tool_name, arguments)
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except KeyError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"Missing required parameter: {exc}"},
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
    """Run the MCP JSON-RPC 2.0 server over stdin/stdout."""
    out_stream = sys.stdout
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

    return 0
