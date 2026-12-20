"""Shared XSS-safe, CSP-compliant Studio & Multiview frontend for Web UI (:8765) and Cockpit (:9090).

Eliminates ~580 lines of duplicated HTML/CSS/JS and removes every inline `onclick` /
`onchange` attribute so strict `script-src 'self'` Content-Security-Policy works cleanly.
"""

from __future__ import annotations

import html


def render_studio_html(mode: str = "http", csrf_token: str = "") -> str:
    """Render shared HTML shell for `mode='http'` (:8765) or `mode='cockpit'` (:9090)."""
    cockpit_script = '<script src="../base1/cockpit.js"></script>\n' if mode == "cockpit" else ""
    safe_token = html.escape(csrf_token, quote=True)
    safe_mode = html.escape(mode, quote=True)
    https_notice = (
        '<div id="httpsNotice" class="notice" style="display:none;">'
        "Cockpit is open over HTTPS on a remote IP: some browsers block embedded HTTP video frames. "
        "Use the <strong>Pop-out</strong> button on each tile (or open Cockpit on "
        "<code>https://localhost:9090</code>) to view live feeds."
        "</div>"
        if mode == "cockpit"
        else '<div id="httpsNotice" style="display:none;"></div>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="trilby-mode" content="{safe_mode}" />
<meta name="trilby-token" content="{safe_token}" />
<title>Trilby Hub — Broadcast Studio &amp; Multiview</title>
{cockpit_script}<style>
  :root {{
    --bg: #0f1117; --card: #181b24; --border: #272c3a;
    --text: #e8ecf4; --muted: #8b94a8; --accent: #6366f1;
    --ok: #22c55e; --rec: #ef4444; --warn: #f59e0b;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); padding: 20px; max-width: 1280px; margin: 0 auto; }}
  header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 18px; border-bottom: 1px solid var(--border); padding-bottom: 14px; gap: 12px; flex-wrap: wrap; }}
  h1 {{ font-size: 1.35rem; font-weight: 700; letter-spacing: -0.02em; }}
  .header-right {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .tabs {{ display: flex; gap: 8px; margin-bottom: 18px; border-bottom: 1px solid var(--border); padding-bottom: 10px; flex-wrap: wrap; }}
  .tab-btn {{ background: transparent; border: 1px solid var(--border); color: var(--muted); padding: 8px 14px; border-radius: 8px; font-size: 0.86rem; font-weight: 600; cursor: pointer; }}
  .tab-btn.active {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
  .tab-panel {{ display: none; }}
  .tab-panel.active {{ display: grid; grid-template-columns: 1fr; gap: 18px; }}
  .badge {{ display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; background: #222634; }}
  .dot {{ width: 8px; height: 8px; border-radius: 50%; background: var(--muted); }}
  .dot.on {{ background: var(--ok); box-shadow: 0 0 8px var(--ok); }}
  .dot.rec {{ background: var(--rec); box-shadow: 0 0 8px var(--rec); }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 18px; }}
  .card h2 {{ font-size: 0.92rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-bottom: 14px; display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
  th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-weight: 600; font-size: 0.76rem; text-transform: uppercase; }}
  button {{ cursor: pointer; border: 1px solid var(--border); background: #232838; color: var(--text); padding: 6px 12px; border-radius: 6px; font-size: 0.82rem; font-weight: 600; }}
  button:hover {{ background: #2d3448; }}
  button.rec-on {{ background: var(--rec); border-color: var(--rec); color: #fff; }}
  button.ok-btn {{ background: #15803d; border-color: #15803d; color: #fff; }}
  button.danger {{ border-color: #7f1d1d; color: #fca5a5; }}
  button.danger:hover {{ background: #7f1d1d; color: #fff; }}
  button.primary {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
  .url-row {{ display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }}
  .url-label {{ width: 175px; font-size: 0.82rem; color: var(--muted); flex-shrink: 0; }}
  .url-val {{ flex: 1; font-family: ui-monospace, monospace; font-size: 0.82rem; background: #10131a; border: 1px solid var(--border); padding: 6px 10px; border-radius: 6px; overflow-x: auto; white-space: nowrap; }}
  input[type=text], select {{ background: #10131a; border: 1px solid var(--border); color: var(--text); padding: 7px 10px; border-radius: 6px; font-size: 0.86rem; }}
  .form-row {{ display: flex; gap: 10px; flex-wrap: wrap; align-items: flex-end; margin-bottom: 12px; }}
  .field {{ display: flex; flex-direction: column; gap: 4px; }}
  .field label {{ font-size: 0.76rem; color: var(--muted); }}
  .chk {{ display: inline-flex; align-items: center; gap: 6px; font-size: 0.84rem; color: var(--text); padding: 6px 4px; }}
  .meta {{ font-size: 0.82rem; color: var(--muted); margin-top: 6px; }}
  .empty {{ color: var(--muted); font-size: 0.9rem; padding: 12px 0; }}
  .msg {{ font-size: 0.84rem; margin-top: 8px; min-height: 1.2em; }}
  .msg.ok {{ color: var(--ok); }}
  .msg.err {{ color: #f87171; }}
  .notice {{ font-size: 0.82rem; color: #fde68a; background: rgba(245, 158, 11, 0.12); border: 1px solid rgba(245, 158, 11, 0.35); padding: 10px 12px; border-radius: 8px; margin-bottom: 14px; }}
  .mv-toolbar {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
  .mv-grid {{ display: grid; gap: 12px; grid-template-columns: repeat(2, 1fr); }}
  .mv-grid.cols-1 {{ grid-template-columns: 1fr; }}
  .mv-grid.cols-2 {{ grid-template-columns: repeat(2, 1fr); }}
  .mv-grid.cols-3 {{ grid-template-columns: repeat(3, 1fr); }}
  @media (max-width: 820px) {{ .mv-grid.cols-2, .mv-grid.cols-3 {{ grid-template-columns: 1fr; }} }}
  .mv-tile {{ background: #0a0c10; border: 1px solid var(--border); border-radius: 8px; overflow: hidden; display: flex; flex-direction: column; }}
  .mv-bar {{ display: flex; justify-content: space-between; align-items: center; padding: 7px 10px; background: #141822; border-bottom: 1px solid var(--border); font-size: 0.82rem; gap: 8px; }}
  .mv-frame-wrap {{ position: relative; width: 100%; aspect-ratio: 16 / 9; background: #000; }}
  .mv-frame-wrap iframe {{ position: absolute; inset: 0; width: 100%; height: 100%; border: 0; }}
</style>
</head>
<body>
  <header>
    <div>
      <h1>Trilby Hub</h1>
      <div class="meta" id="metaLine">Connecting...</div>
    </div>
    <div class="header-right">
      <button type="button" id="hubToggleBtn" class="ok-btn" data-action="hub-control" data-arg="up">Start Hub</button>
      <div class="badge"><span class="dot" id="hubDot"></span><span id="hubState">Checking</span></div>
    </div>
  </header>

  <div id="globalMsg" class="msg" style="margin-bottom:10px;"></div>

  <nav class="tabs">
    <button type="button" class="tab-btn active" data-action="switch-tab" data-tab="studio">Studio &amp; Streams</button>
    <button type="button" class="tab-btn" data-action="switch-tab" data-tab="relays">Multistream (RTMP)</button>
    <button type="button" class="tab-btn" data-action="switch-tab" data-tab="cameras">IP Cameras</button>
    <button type="button" class="tab-btn" data-action="switch-tab" data-tab="multiview">Multiview Mosaic</button>
  </nav>

  <div id="tab-studio" class="tab-panel active">
    <section class="card">
      <h2>
        <span>Live Streams &amp; Native fMP4 Recording</span>
        <span class="mv-toolbar">
          <label for="segSelect" style="font-size:0.78rem;color:var(--muted);">fMP4 block:</label>
          <select id="segSelect">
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
      <h2>Quick Ingest &amp; Studio URLs</h2>
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:14px;">
        <label for="camName" style="font-size:0.85rem;color:var(--muted);">Stream name:</label>
        <input id="camName" type="text" value="cam1" style="width:180px;" />
      </div>
      <div id="urlsArea"></div>
      <div class="meta" id="recDirLine"></div>
    </section>
  </div>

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
        <button type="button" class="primary" data-action="add-relay">Add Destination</button>
      </div>
      <div class="meta">Uses <code>ffmpeg -c:v copy</code> (~0% video CPU) + AAC audio so YouTube/Twitch/Cloudflare work even when OBS sends Opus for WebRTC preview.</div>
      <div id="relMsg" class="msg"></div>
    </section>

    <section class="card">
      <h2>Configured RTMP Destinations</h2>
      <div id="relaysArea" class="empty">No RTMP destinations configured yet.</div>
    </section>
  </div>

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
        <button type="button" class="primary" data-action="add-camera">Add Camera</button>
      </div>
      <div id="camMsg" class="msg"></div>
    </section>

    <section class="card">
      <h2>Configured IP Cameras</h2>
      <div id="camerasArea" class="empty">No IP cameras configured yet.</div>
    </section>
  </div>

  <div id="tab-multiview" class="tab-panel">
    <section class="card">
      <h2>
        <span>Live Multiview Mosaic</span>
        <span class="mv-toolbar">
          <label for="mvCols" style="font-size:0.78rem;color:var(--muted);">Grid:</label>
          <select id="mvCols">
            <option value="1">1×1</option>
            <option value="2" selected>2×2</option>
            <option value="3">3×3</option>
          </select>
          <label for="mvProto" style="font-size:0.78rem;color:var(--muted);">Protocol:</label>
          <select id="mvProto">
            <option value="webrtc" selected>WebRTC (~0.2s)</option>
            <option value="hls">LL-HLS (~2s)</option>
          </select>
          <button type="button" data-action="reload-mv">Reload Feeds</button>
        </span>
      </h2>
      {https_notice}
      <div id="multiviewArea" class="empty">No streams or cameras available yet.</div>
    </section>
  </div>

<script src="studio.js"></script>
</body>
</html>
"""


def render_studio_js() -> str:
    """Return shared externalized `studio.js` (strict CSP safe, zero inline handlers)."""
    return r"""(() => {
"use strict";

const MODE = (document.querySelector('meta[name="trilby-mode"]')?.content || "http").trim();
const CSRF_TOKEN = (document.querySelector('meta[name="trilby-token"]')?.content || "").trim();

let lastStatus = null;
let currentTab = "studio";
let lastMvSignature = "";
let pollInFlight = false;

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

// Transport abstraction: HTTP REST (:8765) vs non-login Cockpit spawn (:9090)
function runCockpitCli(args) {
  // Use `sh -c` (NOT `-lc`) so /etc/profile banners never corrupt stdout JSON
  const cmd = [
    "sh", "-c",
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

async function httpPost(endpoint, payload) {
  const res = await fetch(endpoint, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Trilby-Token": CSRF_TOKEN
    },
    body: JSON.stringify(payload)
  });
  let out = {};
  try { out = await res.json(); } catch (_) {}
  return { ok: Boolean(res.ok && out.ok), error: out.error || (res.ok ? null : `HTTP ${res.status}`) };
}

const Transport = {
  async getStatus() {
    if (MODE === "cockpit") {
      const res = await runCockpitCli(["hub", "status", "--json"]);
      try {
        return JSON.parse(res.out);
      } catch (_) {
        throw new Error(res.out || res.err || "Failed to parse `trilby hub status --json`.");
      }
    }
    const res = await fetch("/api/status", { headers: { "X-Trilby-Token": CSRF_TOKEN } });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  },

  async hubControl(action) {
    if (MODE === "cockpit") {
      const r = await runCockpitCli(["hub", action]);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/hub/control", { action });
  },

  async setSegment(segment) {
    if (MODE === "cockpit") {
      const r = await runCockpitCli(["hub", "segment", segment]);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/segment", { segment });
  },

  async toggleRecord(path, record) {
    if (MODE === "cockpit") {
      const r = await runCockpitCli(["hub", "record", path, record ? "on" : "off"]);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/record", { path, record });
  },

  async addCamera(payload) {
    if (MODE === "cockpit") {
      const args = ["hub", "add", payload.name, payload.source, "--retention", payload.retention];
      if (payload.record) args.push("--record");
      if (!payload.on_demand) args.push("--always-on");
      const r = await runCockpitCli(args);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/cameras/add", payload);
  },

  async removeCamera(name) {
    if (MODE === "cockpit") {
      const r = await runCockpitCli(["hub", "remove", name]);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/cameras/remove", { name });
  },

  async addRelay(payload) {
    if (MODE === "cockpit") {
      const r = await runCockpitCli(["hub", "relay", "add", payload.name, payload.stream, payload.url]);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/relays/add", payload);
  },

  async relayAction(action, name) {
    if (MODE === "cockpit") {
      const r = await runCockpitCli(["hub", "relay", action, name]);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost(`/api/relays/${action}`, { name });
  }
};

function switchTab(name) {
  currentTab = name;
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab-panel").forEach(p => p.classList.toggle("active", p.id === `tab-${name}`));
  if (name === "multiview") {
    if (MODE === "cockpit") {
      const isRemoteHttps = window.location.protocol === "https:" &&
        window.location.hostname !== "localhost" && window.location.hostname !== "127.0.0.1";
      const notice = document.getElementById("httpsNotice");
      if (notice) notice.style.display = isRemoteHttps ? "block" : "none";
    }
    renderMultiview(false);
  }
}

async function copyText(txt, btn) {
  const finish = (ok) => {
    const old = btn.textContent;
    btn.textContent = ok ? "Copied" : "Failed";
    setTimeout(() => { btn.textContent = old; }, 1200);
  };
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(txt);
      finish(true);
      return;
    }
  } catch (_) {}
  try {
    const ta = document.createElement("textarea");
    ta.value = txt;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    finish(ok);
  } catch (_) {
    finish(false);
  }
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
    rows.push(["Tailscale WebRTC Preview", `http://${ts}:8889/${cam}`]);
  }
  const el = document.getElementById("urlsArea");
  el.innerHTML = rows.map(([label, val]) => `
    <div class="url-row">
      <div class="url-label">${esc(label)}</div>
      <div class="url-val">${esc(val)}</div>
      <button type="button" data-action="copy" data-copy="${esc(val)}">Copy</button>
    </div>
  `).join("");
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
          ? `<button type="button" class="rec-on" data-action="relay-op" data-op="stop" data-name="${esc(r.name)}">STOP</button>`
          : `<button type="button" class="ok-btn" data-action="relay-op" data-op="start" data-name="${esc(r.name)}">START LIVE</button>`;
        return `<tr>
          <td><strong>${esc(r.name)}</strong></td>
          <td><span class="badge"><span class="dot ${r.running ? "rec" : ""}"></span>${r.running ? "STREAMING" : "STOPPED"}</span></td>
          <td>${esc(r.stream)}</td>
          <td style="font-family:ui-monospace,monospace;font-size:0.8rem;">${esc(r.url_masked)}</td>
          <td style="display:flex;gap:6px;">
            ${btn}
            <button type="button" class="danger" data-action="relay-op" data-op="remove" data-name="${esc(r.name)}">Remove</button>
          </td>
        </tr>`;
      }).join("")}
    </tbody>
  </table>`;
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
          ? `<button type="button" class="rec-on" data-action="toggle-rec" data-name="${esc(c.name)}" data-rec="1">STOP REC</button>`
          : `<button type="button" data-action="toggle-rec" data-name="${esc(c.name)}" data-rec="0">REC</button>`;
        return `<tr>
          <td><strong>${esc(c.name)}</strong></td>
          <td><span class="badge"><span class="dot ${c.record ? "rec" : (c.ready ? "on" : "")}"></span>${c.record ? "REC" : (c.ready ? "LIVE" : "IDLE")}</span></td>
          <td style="font-family:ui-monospace,monospace;font-size:0.8rem;">${esc(c.source_masked)}</td>
          <td>${esc(c.retention)}</td>
          <td>${c.on_demand ? "On-demand" : "Always-on"}</td>
          <td style="display:flex;gap:6px;flex-wrap:wrap;">
            ${recBtn}
            <button type="button" data-action="open-url" data-url="${esc(webrtcUrl)}">WebRTC</button>
            <button type="button" data-action="open-url" data-url="${esc(hlsUrl)}">HLS</button>
            <button type="button" class="danger" data-action="remove-camera" data-name="${esc(c.name)}">Remove</button>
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
        <span><span class="dot ${item.recording ? "rec" : (item.ready ? "on" : "")}" style="display:inline-block;margin-right:6px;"></span><strong>${esc(item.name)}</strong></span>
        <button type="button" style="padding:3px 8px;font-size:0.74rem;" data-action="open-url" data-url="${esc(src)}">Pop-out</button>
      </div>
      <div class="mv-frame-wrap">
        <iframe src="${esc(src)}" allow="autoplay; fullscreen" allowfullscreen></iframe>
      </div>
    </div>`;
  }).join("");
}

async function pollStatus() {
  if (pollInFlight) return;
  pollInFlight = true;
  try {
    const data = await Transport.getStatus();
    lastStatus = data;

    const dot = document.getElementById("hubDot");
    const st = document.getElementById("hubState");
    const toggleBtn = document.getElementById("hubToggleBtn");
    const meta = document.getElementById("metaLine");
    const recLine = document.getElementById("recDirLine");

    if (data.online) {
      dot.className = "dot on";
      st.textContent = "Trilby Hub is ONLINE";
      if (toggleBtn) {
        toggleBtn.textContent = "Stop Hub";
        toggleBtn.className = "danger";
        toggleBtn.dataset.arg = "stop";
      }
      meta.textContent = `LAN: ${data.lan_ip}` + (data.tailscale_ip ? ` · Tailscale: ${data.tailscale_ip}` : "") + ` · API: ${data.api_base}`;
    } else {
      dot.className = "dot";
      st.textContent = "Trilby Hub OFFLINE";
      if (toggleBtn) {
        toggleBtn.textContent = "Start Hub";
        toggleBtn.className = "ok-btn";
        toggleBtn.dataset.arg = "up";
      }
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
              ? `<button type="button" class="rec-on" data-action="toggle-rec" data-name="${esc(p.name)}" data-rec="1">STOP REC</button>`
              : `<button type="button" data-action="toggle-rec" data-name="${esc(p.name)}" data-rec="0">REC (fMP4)</button>`;
            const prevUrl = `http://${host}:8889/${encodeURIComponent(p.name)}`;
            const hlsUrl = `http://${host}:8888/${encodeURIComponent(p.name)}`;
            return `<tr>
              <td><strong>${esc(p.name)}</strong></td>
              <td><span class="badge"><span class="dot ${p.recording ? "rec" : (p.ready ? "on" : "")}"></span>${p.recording ? "REC" : (p.ready ? "LIVE" : "IDLE")}</span></td>
              <td>${esc(p.source_type)}</td>
              <td>${mb} MB</td>
              <td>${p.readers_count}</td>
              <td style="display:flex;gap:6px;">
                ${recBtn}
                <button type="button" data-action="open-url" data-url="${esc(prevUrl)}">WebRTC</button>
                <button type="button" data-action="open-url" data-url="${esc(hlsUrl)}">HLS</button>
              </td>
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
    document.getElementById("metaLine").textContent = String(e.message || e);
  } finally {
    pollInFlight = false;
  }
}

function scheduleNextPoll() {
  setTimeout(async () => {
    await pollStatus();
    scheduleNextPoll();
  }, MODE === "cockpit" ? 3000 : 2500);
}

// Delegated event handling (zero inline JS attributes anywhere in DOM)
document.addEventListener("click", async (ev) => {
  const btn = ev.target.closest("button[data-action]");
  if (!btn) return;
  const act = btn.dataset.action;

  if (act === "switch-tab") {
    switchTab(btn.dataset.tab);
    return;
  }
  if (act === "copy") {
    await copyText(btn.dataset.copy || "", btn);
    return;
  }
  if (act === "open-url") {
    const url = btn.dataset.url || "";
    if (url.startsWith("http://") || url.startsWith("https://")) {
      window.open(url, "_blank", "noopener");
    }
    return;
  }
  if (act === "reload-mv") {
    renderMultiview(true);
    return;
  }
  if (act === "hub-control") {
    const op = btn.dataset.arg;
    const g = document.getElementById("globalMsg");
    btn.disabled = true;
    g.className = "msg";
    g.textContent = op === "up" ? "Starting MediaMTX (Trilby Hub)..." : "Stopping Trilby Hub...";
    try {
      const out = await Transport.hubControl(op);
      g.className = out.ok ? "msg ok" : "msg err";
      g.textContent = out.ok ? (op === "up" ? "Trilby Hub is ONLINE." : "Trilby Hub stopped.") : (out.error || "Failed.");
      await pollStatus();
    } finally {
      btn.disabled = false;
    }
    return;
  }
  if (act === "toggle-rec") {
    const name = btn.dataset.name;
    const currentlyOn = btn.dataset.rec === "1";
    await Transport.toggleRecord(name, !currentlyOn);
    await pollStatus();
    return;
  }
  if (act === "add-camera") {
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
    msg.textContent = "Saving camera...";
    const out = await Transport.addCamera({ name, source, retention, record, on_demand });
    if (out.ok) {
      msg.className = "msg ok";
      msg.textContent = `Camera '${name}' saved.`;
      document.getElementById("ipName").value = "";
      document.getElementById("ipSource").value = "";
      await pollStatus();
    } else {
      msg.className = "msg err";
      msg.textContent = out.error || "Failed to add camera.";
    }
    return;
  }
  if (act === "remove-camera") {
    const name = btn.dataset.name;
    if (!confirm(`Remove IP camera '${name}'?`)) return;
    await Transport.removeCamera(name);
    await pollStatus();
    return;
  }
  if (act === "add-relay") {
    const msg = document.getElementById("relMsg");
    const name = document.getElementById("relName").value.trim();
    const stream = document.getElementById("relStream").value.trim() || "cam1";
    const url = document.getElementById("relUrl").value.trim();
    if (!name || !url) {
      msg.className = "msg err";
      msg.textContent = "Please provide Destination Name and RTMP URL.";
      return;
    }
    const out = await Transport.addRelay({ name, stream, url });
    if (out.ok) {
      msg.className = "msg ok";
      msg.textContent = `Destination '${name}' saved. Click START LIVE when '${stream}' is LIVE.`;
      document.getElementById("relName").value = "";
      document.getElementById("relUrl").value = "";
      await pollStatus();
    } else {
      msg.className = "msg err";
      msg.textContent = out.error || "Invalid RTMP URL or name.";
    }
    return;
  }
  if (act === "relay-op") {
    const op = btn.dataset.op;
    const name = btn.dataset.name;
    if (op === "remove" && !confirm(`Remove RTMP destination '${name}'?`)) return;
    const msg = document.getElementById("relMsg");
    msg.className = "msg";
    msg.textContent = `${op} '${name}'...`;
    const out = await Transport.relayAction(op, name);
    msg.className = out.ok ? "msg ok" : "msg err";
    msg.textContent = out.ok ? `Relay '${name}': ${op} OK.` : (out.error || `Failed to ${op} '${name}'.`);
    await pollStatus();
  }
});

document.getElementById("camName")?.addEventListener("input", refreshUrls);
document.getElementById("mvCols")?.addEventListener("change", () => renderMultiview(true));
document.getElementById("mvProto")?.addEventListener("change", () => renderMultiview(true));
document.getElementById("segSelect")?.addEventListener("change", async (ev) => {
  const val = ev.target.value;
  const g = document.getElementById("globalMsg");
  g.className = "msg";
  g.textContent = `Updating fMP4 block size to ${val}...`;
  const out = await Transport.setSegment(val);
  g.className = out.ok ? "msg ok" : "msg err";
  g.textContent = out.ok ? `fMP4 recording block size set to ${val}.` : (out.error || "Failed.");
});

if (MODE === "cockpit" && typeof cockpit !== "undefined") {
  cockpit.transport.wait(async () => {
    await pollStatus();
    scheduleNextPoll();
  });
} else {
  (async () => {
    await pollStatus();
    scheduleNextPoll();
  })();
}
})();
"""
