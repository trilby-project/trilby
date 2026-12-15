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

CONTAINER_NAME = "trilby-hub-mediamtx"
MEDIAMTX_IMAGE = "docker.io/bluenviron/mediamtx:latest"
DEFAULT_API_BASE = "http://127.0.0.1:9997"


def _default_recordings_dir() -> Path:
    for candidate in ("Vídeos", "Videos"):
        p = Path.home() / candidate
        if p.is_dir():
            return p / "TrilbyHub"
    return Path.home() / "TrilbyHub"


def _render_mediamtx_yml(record_base: str, segment_duration: str = "10m") -> str:
    return (
        "# Managed by Trilby Hub (`trilby hub up`)\n"
        "logLevel: info\n"
        "\n"
        "# REST API bound to localhost only for security\n"
        "api: yes\n"
        "apiAddress: 127.0.0.1:9997\n"
        "\n"
        "# Core low-latency broadcast protocols\n"
        "rtsp: yes\n"
        "rtspAddress: :8554\n"
        "rtmp: yes\n"
        "rtmpAddress: :1935\n"
        "srt: yes\n"
        "srtAddress: :8890\n"
        "webrtc: yes\n"
        "webrtcAddress: :8889\n"
        "webrtcLocalUDPAddress: :8189\n"
        "webrtcLocalTCPAddress: :8189\n"
        "hls: yes\n"
        "hlsAddress: :8888\n"
        "hlsVariant: lowLatency\n"
        "\n"
        "pathDefaults:\n"
        "  record: no\n"
        "  recordFormat: fmp4\n"
        "  recordPartDuration: 1s\n"
        f"  recordSegmentDuration: {segment_duration}\n"
        "  recordDeleteAfter: 0s\n"
        f"  recordPath: {record_base}/%path/%Y-%m-%d_%H-%M-%S\n"
        "\n"
        "paths:\n"
        "  all_others:\n"
    )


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

    rec_dir = Path(recordings_dir).expanduser().resolve() if recordings_dir else _default_recordings_dir()
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    rec_dir.mkdir(parents=True, exist_ok=True)

    # Check if already responding
    code, _ = _api_request("GET", "/v3/config/global/get", timeout=1.0)
    if code == 200:
        print("Trilby Hub (MediaMTX) is already running on 127.0.0.1:9997.")
        return 0

    record_base = "/recordings" if chosen == "podman" else str(rec_dir)
    MEDIAMTX_YML.write_text(_render_mediamtx_yml(record_base, segment_duration), encoding="utf-8")
    STATE_FILE.write_text(
        json.dumps(
            {
                "runtime": chosen,
                "recordings_dir": str(rec_dir),
                "segment_duration": segment_duration,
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
    return 0


def get_hub_status_data(api_base: str = DEFAULT_API_BASE) -> dict[str, Any]:
    """Query MediaMTX REST API and return normalized status dictionary."""
    code, paths_resp = _api_request("GET", "/v3/paths/list", api_base=api_base)
    if code != 200:
        return {
            "online": False,
            "api_base": api_base,
            "error": paths_resp.get("error", f"HTTP {code}"),
            "paths": [],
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
    for item in (paths_resp.get("items") or []) if isinstance(paths_resp, dict) else []:
        name = str(item.get("name", ""))
        source = item.get("source") or {}
        readers = item.get("readers") or []
        paths_out.append(
            {
                "name": name,
                "ready": bool(item.get("ready", False)),
                "source_type": str(source.get("type", "none")) if isinstance(source, dict) else "none",
                "tracks": list(item.get("tracks") or []),
                "bytes_received": int(item.get("bytesReceived", 0)),
                "bytes_sent": int(item.get("bytesSent", 0)),
                "readers_count": len(readers),
                "recording": rec_map.get(name, False),
            }
        )

    return {
        "online": True,
        "api_base": api_base,
        "paths": paths_out,
        "lan_ip": _detect_lan_ip(),
        "tailscale_ip": _detect_tailscale_ip(),
        "recordings_dir": _get_recordings_dir_str(),
    }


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
<title>Trilby Hub — Broadcast Studio</title>
<style>
  :root {
    --bg: #0f1117; --card: #181b24; --border: #272c3a;
    --text: #e8ecf4; --muted: #8b94a8; --accent: #6366f1;
    --ok: #22c55e; --rec: #ef4444; --warn: #f59e0b;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); padding: 24px; max-width: 1080px; margin: 0 auto; }
  header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px; border-bottom: 1px solid var(--border); padding-bottom: 16px; }
  h1 { font-size: 1.35rem; font-weight: 700; letter-spacing: -0.02em; }
  .badge { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; background: #222634; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); }
  .dot.on { background: var(--ok); box-shadow: 0 0 8px var(--ok); }
  .dot.rec { background: var(--rec); box-shadow: 0 0 8px var(--rec); }
  .grid { display: grid; grid-template-columns: 1fr; gap: 18px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 18px; }
  .card h2 { font-size: 0.95rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-bottom: 14px; }
  table { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
  th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); }
  th { color: var(--muted); font-weight: 600; font-size: 0.78rem; text-transform: uppercase; }
  button { cursor: pointer; border: 1px solid var(--border); background: #232838; color: var(--text); padding: 6px 12px; border-radius: 6px; font-size: 0.82rem; font-weight: 600; }
  button:hover { background: #2d3448; }
  button.rec-on { background: var(--rec); border-color: var(--rec); color: #fff; }
  button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
  .url-row { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
  .url-label { width: 170px; font-size: 0.82rem; color: var(--muted); flex-shrink: 0; }
  .url-val { flex: 1; font-family: ui-monospace, monospace; font-size: 0.82rem; background: #10131a; border: 1px solid var(--border); padding: 6px 10px; border-radius: 6px; overflow-x: auto; white-space: nowrap; }
  input[type=text] { background: #10131a; border: 1px solid var(--border); color: var(--text); padding: 6px 10px; border-radius: 6px; font-size: 0.88rem; width: 180px; }
  .meta { font-size: 0.82rem; color: var(--muted); margin-top: 8px; }
  .empty { color: var(--muted); font-size: 0.9rem; padding: 12px 0; }
</style>
</head>
<body>
  <header>
    <div>
      <h1>Trilby Hub</h1>
      <div class="meta" id="metaLine">Connecting to MediaMTX REST API...</div>
    </div>
    <div class="badge"><span class="dot" id="hubDot"></span><span id="hubState">Checking</span></div>
  </header>

  <div class="grid">
    <section class="card">
      <h2>Live Streams & Native fMP4 Recording</h2>
      <div id="streamsArea" class="empty">Loading...</div>
    </section>

    <section class="card">
      <h2>Quick Ingest & Studio URLs</h2>
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:14px;">
        <label for="camName" style="font-size:0.85rem;color:var(--muted);">Stream name:</label>
        <input id="camName" type="text" value="cam1" oninput="refreshUrls()" />
        <button class="primary" onclick="openPreview()">Open WebRTC Preview</button>
      </div>
      <div id="urlsArea"></div>
      <div class="meta" id="recDirLine"></div>
    </section>
  </div>

<script>
let lastStatus = null;

function copyText(txt, btn) {
  navigator.clipboard.writeText(txt).then(() => {
    const old = btn.textContent;
    btn.textContent = "Copied";
    setTimeout(() => btn.textContent = old, 1200);
  });
}

async function toggleRec(name, currentlyOn) {
  await fetch("/api/record", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: name, record: !currentlyOn })
  });
  pollStatus();
}

function openPreview() {
  const cam = (document.getElementById("camName").value || "cam1").trim();
  const host = (window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost")
    ? "127.0.0.1"
    : ((lastStatus && lastStatus.lan_ip) ? lastStatus.lan_ip : "127.0.0.1");
  window.open(`http://${host}:8889/${encodeURIComponent(cam)}`, "_blank");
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
      <div class="url-label">${label}</div>
      <div class="url-val">${val}</div>
      <button onclick='copyText(${JSON.stringify(val)}, this)'>Copy</button>
    </div>
  `).join("");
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

    const area = document.getElementById("streamsArea");
    if (!data.online) {
      area.innerHTML = `<div class="empty">MediaMTX is offline. Start it with <code>trilby hub up</code>.</div>`;
    } else if (!data.paths.length) {
      area.innerHTML = `<div class="empty">No active streams yet. Publish via SRT (:8890), RTMP (:1935) or WebRTC (:8889).</div>`;
    } else {
      area.innerHTML = `<table>
        <thead><tr><th>Stream</th><th>State</th><th>Source</th><th>Received</th><th>Readers</th><th>Actions</th></tr></thead>
        <tbody>
          ${data.paths.map(p => {
            const mb = (p.bytes_received / (1024 * 1024)).toFixed(1);
            const recBtn = p.recording
              ? `<button class="rec-on" onclick='toggleRec(${JSON.stringify(p.name)}, true)'>STOP REC</button>`
              : `<button onclick='toggleRec(${JSON.stringify(p.name)}, false)'>REC (fMP4)</button>`;
            const prevHost = (window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost")
              ? "127.0.0.1"
              : data.lan_ip;
            const prevUrl = `http://${prevHost}:8889/${encodeURIComponent(p.name)}`;
            const hlsUrl = `http://${prevHost}:8888/${encodeURIComponent(p.name)}`;
            return `<tr>
              <td><strong>${p.name}</strong></td>
              <td><span class="badge"><span class="dot ${p.recording ? 'rec' : (p.ready ? 'on' : '')}"></span>${p.recording ? 'REC' : (p.ready ? 'LIVE' : 'IDLE')}</span></td>
              <td>${p.source_type}</td>
              <td>${mb} MB</td>
              <td>${p.readers_count}</td>
              <td style="display:flex;gap:6px;">${recBtn}<button onclick="window.open('${prevUrl}','_blank')">WebRTC</button><button onclick="window.open('${hlsUrl}','_blank')">HLS</button></td>
            </tr>`;
          }).join("")}
        </tbody>
      </table>`;
    }
    refreshUrls();
  } catch (e) {
    document.getElementById("hubState").textContent = "UI Error";
  }
}

pollStatus();
setInterval(pollStatus, 2000);
</script>
</body>
</html>
"""


def hub_ui(host: str = "127.0.0.1", port: int = 8765) -> int:
    """Serve the lightweight Trilby Hub studio web UI."""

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
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path == "/api/record":
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode("utf-8", errors="replace")
                try:
                    data = json.loads(body)
                    path_name = str(data["path"])
                    rec = bool(data["record"])
                except (json.JSONDecodeError, KeyError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid payload"})
                    return
                rc = hub_record(path_name, "on" if rec else "off")
                self._send_json(HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_GATEWAY, {"ok": rc == 0})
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
