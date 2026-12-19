"""Native Fedora / RHEL Cockpit plugin for Trilby Hub.

Installs a self-contained Cockpit package (`manifest.json` + `index.html`) into:
  - User scope (no sudo required): ~/.local/share/cockpit/trilby-hub/
  - System scope (--system / RPM): /usr/share/cockpit/trilby-hub/

Talks directly to the local host over Cockpit's authenticated session using
`cockpit.spawn` — no separate `trilby hub ui` daemon required.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

USER_COCKPIT_DIR = (
    Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    / "cockpit"
    / "trilby-hub"
)
SYSTEM_COCKPIT_DIR = Path("/usr/share/cockpit/trilby-hub")


def render_cockpit_manifest() -> str:
    """Return Cockpit package manifest.json for the Trilby Hub sidebar tab."""
    manifest = {
        "version": 0,
        "requires": {
            "cockpit": "122",
        },
        "menu": {
            "index": {
                "label": "Trilby Hub",
                "order": 55,
                "keywords": [
                    {
                        "matches": [
                            "trilby",
                            "mediamtx",
                            "broadcast",
                            "rtsp",
                            "srt",
                            "webrtc",
                            "camera",
                            "multiview",
                            "streaming",
                        ]
                    }
                ],
            }
        },
        "content-security-policy": (
            "default-src 'self' 'unsafe-inline'; "
            "frame-src http: https:; "
            "connect-src 'self' http: https:;"
        ),
    }
    return json.dumps(manifest, indent=2) + "\n"


def render_cockpit_html() -> str:
    """Return the native Cockpit index.html application for Trilby Hub."""
    return r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Trilby Hub</title>
<script src="../base1/cockpit.js"></script>
<style>
  :root {
    --bg: #0f1117; --card: #181b24; --border: #272c3a;
    --text: #e8ecf4; --muted: #8b94a8; --accent: #6366f1;
    --ok: #22c55e; --rec: #ef4444; --warn: #f59e0b;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); padding: 20px; }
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
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  button.rec-on { background: var(--rec); border-color: var(--rec); color: #fff; }
  button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
  button.ok-btn { background: #15803d; border-color: #15803d; color: #fff; }
  button.danger { border-color: #7f1d1d; color: #fca5a5; }
  button.danger:hover { background: #7f1d1d; color: #fff; }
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
  .notice { font-size: 0.82rem; color: #fde68a; background: rgba(245, 158, 11, 0.12); border: 1px solid rgba(245, 158, 11, 0.35); padding: 10px 12px; border-radius: 8px; margin-bottom: 14px; }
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
      <div class="meta" id="metaLine">Connecting via Cockpit...</div>
    </div>
    <div class="header-right">
      <button id="btnUp" class="ok-btn" onclick="hubControl('up')">Start Hub</button>
      <button id="btnStop" class="danger" onclick="hubControl('stop')">Stop Hub</button>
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
      <div id="httpsNotice" class="notice" style="display:none;">
        Cockpit is open over HTTPS on a remote IP: some browsers block embedded HTTP video frames. Use the <strong>Pop-out</strong> buttons on each tile (or open Cockpit on <code>https://localhost:9090</code>) to view live feeds.
      </div>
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

function runTrilby(args) {
  const cmd = [
    "sh", "-lc",
    'PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:$PATH" exec trilby "$@"',
    "--",
    ...args
  ];
  return new Promise((resolve) => {
    let out = "";
    const proc = cockpit.spawn(cmd, { err: "out" });
    proc.stream(data => { out += data; });
    proc.done(() => resolve({ ok: true, out }));
    proc.fail(err => resolve({ ok: false, out, err: String(err) }));
  });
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
    const isRemoteHttps = window.location.protocol === "https:" &&
      window.location.hostname !== "localhost" && window.location.hostname !== "127.0.0.1";
    document.getElementById("httpsNotice").style.display = isRemoteHttps ? "block" : "none";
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
  const res = await runTrilby(["hub", action]);
  if (res.ok) {
    g.className = "msg ok";
    g.textContent = action === "up" ? "Trilby Hub is ONLINE." : "Trilby Hub stopped.";
  } else {
    g.className = "msg err";
    g.textContent = res.out || res.err || "Command failed.";
  }
  pollStatus();
}

async function setSegment(val) {
  const g = document.getElementById("globalMsg");
  g.className = "msg";
  g.textContent = `Updating fMP4 block size to ${val}...`;
  const res = await runTrilby(["hub", "segment", val]);
  g.className = res.ok ? "msg ok" : "msg err";
  g.textContent = res.ok ? `fMP4 recording block size set to ${val}.` : (res.out || res.err || "Failed.");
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
  const res = await runTrilby(["hub", "relay", "add", name, stream, url]);
  if (res.ok) {
    msg.className = "msg ok";
    msg.textContent = `Destination '${name}' saved.`;
    document.getElementById("relName").value = "";
    document.getElementById("relUrl").value = "";
    pollStatus();
  } else {
    msg.className = "msg err";
    msg.textContent = res.out || res.err || "Failed to add relay.";
  }
}

async function relayAction(action, name) {
  const msg = document.getElementById("relMsg");
  if (action === "remove" && !confirm(`Remove RTMP destination '${name}'?`)) return;
  msg.className = "msg";
  msg.textContent = `${action} '${name}'...`;
  const res = await runTrilby(["hub", "relay", action, name]);
  msg.className = res.ok ? "msg ok" : "msg err";
  msg.textContent = res.ok ? `Relay '${name}': ${action} OK.` : (res.out || res.err || `Failed to ${action}.`);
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
  await runTrilby(["hub", "record", name, currentlyOn ? "off" : "on"]);
  pollStatus();
}

async function addCamera() {
  const msg = document.getElementById("camMsg");
  const name = document.getElementById("ipName").value.trim();
  const source = document.getElementById("ipSource").value.trim();
  const retention = document.getElementById("ipRetention").value;
  const record = document.getElementById("ipRecord").checked;
  const onDemand = document.getElementById("ipOnDemand").checked;
  if (!name || !source) {
    msg.className = "msg err";
    msg.textContent = "Please provide both Camera Name and Source URL.";
    return;
  }
  msg.className = "msg";
  msg.textContent = "Saving camera...";
  const args = ["hub", "add", name, source, "--retention", retention];
  if (record) args.push("--record");
  if (!onDemand) args.push("--always-on");
  const res = await runTrilby(args);
  if (res.ok) {
    msg.className = "msg ok";
    msg.textContent = `Camera '${name}' saved.`;
    document.getElementById("ipName").value = "";
    document.getElementById("ipSource").value = "";
    pollStatus();
  } else {
    msg.className = "msg err";
    msg.textContent = res.out || res.err || "Failed to add camera.";
  }
}

async function removeCamera(name) {
  if (!confirm(`Remove IP camera '${name}'?`)) return;
  await runTrilby(["hub", "remove", name]);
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
    area.innerHTML = `<div class="empty">No IP cameras configured yet. Add an RTSP/SRT camera above.</div>`;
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
    area.innerHTML = "MediaMTX is offline. Click <strong>Start Hub</strong> above.";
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
    area.innerHTML = "No active streams or configured IP cameras yet.";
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
        <button style="padding:3px 8px;font-size:0.74rem;" onclick="window.open('${src}','_blank')">Pop-out</button>
      </div>
      <div class="mv-frame-wrap">
        <iframe src="${src}" allow="autoplay; fullscreen" allowfullscreen></iframe>
      </div>
    </div>`;
  }).join("");
}

async function pollStatus() {
  const res = await runTrilby(["hub", "status", "--json"]);
  let data = null;
  try {
    data = JSON.parse(res.out);
  } catch (e) {
    document.getElementById("hubState").textContent = "CLI Error";
    document.getElementById("metaLine").textContent = res.out || res.err || "Could not run `trilby hub status --json`.";
    return;
  }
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
    meta.textContent = `MediaMTX offline (${data.error}). Click Start Hub to launch.`;
  }
  recLine.textContent = `Native fMP4 recordings folder: ${data.recordings_dir}`;
  const segSel = document.getElementById("segSelect");
  if (segSel && data.segment_duration && Array.from(segSel.options).some(o => o.value === data.segment_duration)) {
    segSel.value = data.segment_duration;
  }

  const area = document.getElementById("streamsArea");
  if (!data.online) {
    area.innerHTML = `<div class="empty">MediaMTX is offline. Click <strong>Start Hub</strong> above.</div>`;
  } else if (!data.paths.length) {
    area.innerHTML = `<div class="empty">No active streams yet. Publish via SRT (:8890), RTMP (:1935), WebRTC (:8889) or add an IP camera.</div>`;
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
}

cockpit.transport.wait(() => {
  pollStatus();
  setInterval(pollStatus, 3000);
});
</script>
</body>
</html>
"""


def cockpit_install(system: bool = False, target_dir: Path | None = None) -> int:
    """Install the native Trilby Hub Cockpit plugin."""
    dest = target_dir or (SYSTEM_COCKPIT_DIR if system else USER_COCKPIT_DIR)
    try:
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "manifest.json").write_text(render_cockpit_manifest(), encoding="utf-8")
        (dest / "index.html").write_text(render_cockpit_html(), encoding="utf-8")
    except PermissionError:
        print(
            f"ERROR: Permission denied writing to '{dest}'.\n"
            "Run without --system for a user-level install (no sudo), or run with sudo.",
            file=sys.stderr,
        )
        return 1
    except OSError as exc:
        print(f"ERROR installing Cockpit plugin: {exc}", file=sys.stderr)
        return 1

    print(f"Trilby Hub Cockpit plugin installed to: {dest}")
    print("  1. Ensure Cockpit is enabled: sudo systemctl enable --now cockpit.socket")
    print("  2. Open Cockpit and reload:   https://localhost:9090/trilby-hub")
    return 0


def cockpit_uninstall(system: bool = False, target_dir: Path | None = None) -> int:
    """Uninstall the native Trilby Hub Cockpit plugin."""
    dest = target_dir or (SYSTEM_COCKPIT_DIR if system else USER_COCKPIT_DIR)
    if not dest.exists():
        print(f"Cockpit plugin not found at: {dest}")
        return 0
    try:
        shutil.rmtree(dest)
    except PermissionError:
        print(f"ERROR: Permission denied removing '{dest}'. Try with sudo.", file=sys.stderr)
        return 1
    print(f"Removed Trilby Hub Cockpit plugin from: {dest}")
    return 0


def cockpit_status() -> int:
    """Check whether the Trilby Hub Cockpit plugin is installed and Cockpit is active."""
    user_ok = (USER_COCKPIT_DIR / "manifest.json").is_file()
    sys_ok = (SYSTEM_COCKPIT_DIR / "manifest.json").is_file()

    socket_state = "unknown"
    if shutil.which("systemctl"):
        res = subprocess.run(
            ["systemctl", "is-active", "cockpit.socket"],
            capture_output=True,
            text=True,
            check=False,
        )
        socket_state = res.stdout.strip() or "inactive"

    print("Trilby Hub — Cockpit Plugin Status")
    print(f"  User plugin   ({USER_COCKPIT_DIR}):   {'INSTALLED' if user_ok else 'not installed'}")
    print(f"  System plugin ({SYSTEM_COCKPIT_DIR}): {'INSTALLED' if sys_ok else 'not installed'}")
    print(f"  cockpit.socket: {socket_state}")
    if user_ok or sys_ok:
        print("  URL: https://localhost:9090/trilby-hub")
    else:
        print("  Install with: trilby hub cockpit install")
    return 0 if (user_ok or sys_ok) else 1
