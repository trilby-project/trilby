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
  .tab-btn {{ background: #1E2028; border: 1px solid #2E323E; color: #8E95A5; padding: 8px 14px; border-radius: 8px; font-size: 0.86rem; font-weight: 600; cursor: pointer; transition: background 0.16s ease, border-color 0.16s ease, color 0.16s ease, box-shadow 0.16s ease; }}
  .tab-btn:hover {{ background: #252832; border-color: #4B5263; color: #CBD5E1; }}
  .tab-btn.active {{ background: rgba(226, 232, 240, 0.14); border-color: #CBD5E1; color: #F8FAFC; text-shadow: 0 0 8px rgba(248, 250, 252, 0.45); box-shadow: 0 0 10px rgba(226, 232, 240, 0.14); }}
  .tab-panel {{ display: none; }}
  .tab-panel.active {{ display: grid; grid-template-columns: 1fr; gap: 18px; }}
  .badge {{ display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; background: #222634; }}
  .dot {{ width: 8px; height: 8px; border-radius: 50%; background: var(--muted); }}
  .dot.on {{ background: var(--ok); box-shadow: 0 0 8px var(--ok); }}
  .dot.rec {{ background: var(--rec); box-shadow: 0 0 8px var(--rec); }}
  .dot.warn {{ background: var(--warn); box-shadow: 0 0 8px var(--warn); }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 18px; }}
  .card h2 {{ font-size: 0.92rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-bottom: 14px; display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
  th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-weight: 600; font-size: 0.76rem; text-transform: uppercase; }}
  button {{ cursor: pointer; border: 1px solid #2E323E; background: #1E2028; color: #8E95A5; padding: 6px 12px; border-radius: 6px; font-size: 0.82rem; font-weight: 600; transition: background 0.16s ease, border-color 0.16s ease, color 0.16s ease, box-shadow 0.16s ease; }}
  button:hover {{ background: #252832; border-color: #4B5263; color: #CBD5E1; }}
  button.is-active {{ background: rgba(226, 232, 240, 0.14); border-color: #CBD5E1; color: #F8FAFC; text-shadow: 0 0 8px rgba(248, 250, 252, 0.45); box-shadow: 0 0 10px rgba(226, 232, 240, 0.14); }}
  button.primary, button.ok-btn {{ background: rgba(34, 197, 94, 0.14); border-color: #22c55e; color: #4ade80; text-shadow: 0 0 8px rgba(34, 197, 94, 0.45); box-shadow: 0 0 10px rgba(34, 197, 94, 0.16); }}
  button.primary:hover, button.ok-btn:hover {{ background: rgba(34, 197, 94, 0.28); border-color: #4ade80; color: #dcfce7; text-shadow: 0 0 10px rgba(74, 222, 128, 0.7); box-shadow: 0 0 14px rgba(34, 197, 94, 0.35); }}
  button.rec-off {{ background: rgba(239, 68, 68, 0.10); border-color: #7F1D1D; color: #F87171; }}
  button.rec-off:hover {{ background: rgba(239, 68, 68, 0.18); border-color: #EF4444; color: #FCA5A5; }}
  button.rec-on {{ background: rgba(239, 68, 68, 0.22); border-color: #EF4444; color: #FCA5A5; text-shadow: 0 0 8px rgba(239, 68, 68, 0.55); box-shadow: 0 0 12px rgba(239, 68, 68, 0.25); }}
  button.danger {{ background: rgba(239, 68, 68, 0.10); border-color: #7F1D1D; color: #F87171; }}
  button.danger:hover {{ background: rgba(239, 68, 68, 0.22); border-color: #EF4444; color: #FCA5A5; box-shadow: 0 0 10px rgba(239, 68, 68, 0.22); }}
  button.mark-btn, button.mark-row-btn {{ background: #1E2028; border-color: #2E323E; color: #8E95A5; }}
  button.mark-btn .star-ico, button.mark-row-btn .star-ico {{ color: #CBD5E1; }}
  button.mark-flash {{ background: rgba(248, 250, 252, 0.24) !important; border-color: #FFFFFF !important; color: #FFFFFF !important; text-shadow: 0 0 10px rgba(255, 255, 255, 0.75) !important; box-shadow: 0 0 14px rgba(248, 250, 252, 0.35) !important; }}
  button.webrtc-btn, button.hls-btn {{ background: #1E2028; border-color: #2E323E; color: #8E95A5; }}
  .timer {{ font-family: ui-monospace, monospace; font-variant-numeric: tabular-nums; font-size: 0.78rem; opacity: 0.92; margin-left: 2px; }}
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
  .modal-bg {{ display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.65); z-index: 999; align-items: center; justify-content: center; padding: 16px; }}
  .modal-bg.open {{ display: flex; }}
  .modal {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; width: 100%; max-width: 560px; max-height: 80vh; display: flex; flex-direction: column; padding: 16px; gap: 10px; }}
  .dir-list {{ overflow-y: auto; border: 1px solid var(--border); border-radius: 6px; background: #10131a; max-height: 300px; }}
  .dir-item {{ display: flex; align-items: center; width: 100%; text-align: left; border: 0; border-bottom: 1px solid var(--border); border-radius: 0; background: transparent; padding: 8px 12px; font-weight: 500; }}
  .dir-item:hover {{ background: #1c2230; }}
  .dir-item:last-child {{ border-bottom: 0; }}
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
      <div class="badge"><span class="dot" id="hubDot"></span><span id="hubState">Checking</span><span id="hubUptime" class="timer live-timer" style="display:none;"></span></div>
    </div>
  </header>

  <div id="globalMsg" class="msg" style="margin-bottom:10px;"></div>

  <nav class="tabs">
    <button type="button" class="tab-btn active" data-action="switch-tab" data-tab="studio">Studio &amp; Streams</button>
    <button type="button" class="tab-btn" data-action="switch-tab" data-tab="relays">Multistream (RTMP)</button>
    <button type="button" class="tab-btn" data-action="switch-tab" data-tab="cameras">Cameras (IP &amp; USB)</button>
    <button type="button" class="tab-btn" data-action="switch-tab" data-tab="multiview">Multiview Mosaic</button>
  </nav>

  <div id="tab-studio" class="tab-panel active">
    <section class="card">
      <h2>
        <span>Live Streams &amp; Native fMP4 Recording</span>
        <span class="mv-toolbar">
          <label for="segSelect" style="font-size:0.78rem;color:var(--muted);">REC block:</label>
          <select id="segSelect">
            <option value="5m">5 min</option>
            <option value="10m" selected>10 min</option>
            <option value="15m">15 min</option>
            <option value="30m">30 min</option>
            <option value="1h">1 hour</option>
            <option value="24h">Continuous (24h)</option>
          </select>
        </span>
      </h2>
      <div id="streamsArea" class="empty">Loading...</div>
    </section>

    <section class="card">
      <h2>
        <span>Cue Markers (Live &rarr; <code>trilby clip</code>)</span>
        <button type="button" class="danger" data-action="clear-markers" style="font-size:0.75rem;padding:4px 9px;">Clear All</button>
      </h2>
      <div class="form-row">
        <div class="field">
          <label for="mkStream">Stream</label>
          <input id="mkStream" type="text" value="cam1" style="width:120px;" />
        </div>
        <div class="field" style="flex:1;min-width:190px;">
          <label for="mkLabel">Event Note (optional)</label>
          <input id="mkLabel" type="text" placeholder="Triple / Key quote / Highlight" style="width:100%;" />
        </div>
        <div class="field">
          <label for="mkPreRoll">Pre-roll</label>
          <select id="mkPreRoll">
            <option value="5">-5s</option>
            <option value="10">-10s</option>
            <option value="15" selected>-15s</option>
            <option value="30">-30s</option>
            <option value="60">-60s</option>
          </select>
        </div>
        <div class="field">
          <label for="mkDur">Clip Length</label>
          <select id="mkDur">
            <option value="15">15s</option>
            <option value="30" selected>30s</option>
            <option value="45">45s</option>
            <option value="60">60s</option>
          </select>
        </div>
        <div class="field">
          <label for="mkLayout">Layout</label>
          <select id="mkLayout">
            <option value="crop" selected>9:16 crop</option>
            <option value="blur">9:16 blur</option>
          </select>
        </div>
        <label class="chk"><input id="mkSubs" type="checkbox" /> + Subs</label>
        <label class="chk"><input id="mkClean" type="checkbox" /> Clean Audio</label>
        <button type="button" class="mark-btn" data-action="add-marker"><span class="star-ico">&#9733;</span> Mark Now</button>
      </div>
      <div id="mkMsg" class="msg"></div>
      <div id="markersArea" class="empty">No cue markers yet. Click <strong>&#9733; Mark</strong> during a recording to bookmark moments for <code>trilby clip</code>.</div>
    </section>

    <section class="card">
      <h2>Quick Ingest &amp; Studio URLs</h2>
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:14px;">
        <label for="camName" style="font-size:0.85rem;color:var(--muted);">Stream name:</label>
        <input id="camName" type="text" value="cam1" style="width:180px;" />
      </div>
      <div id="urlsArea"></div>
      <div class="form-row" style="margin-top:14px;margin-bottom:0;">
        <div class="field" style="flex:1;min-width:260px;">
          <label for="recDirInput">Recordings folder (fMP4 + rendered clips)</label>
          <input id="recDirInput" type="text" placeholder="/home/user/Videos/TrilbyHub" style="width:100%;" />
        </div>
        <button type="button" data-action="browse-rec-dir">Browse...</button>
        <button type="button" class="primary" data-action="save-rec-dir">Apply</button>
      </div>
      <div id="recDirMsg" class="msg"></div>
    </section>
  </div>

  <div id="dirModal" class="modal-bg">
    <div class="modal">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong style="font-size:0.95rem;">Select Recordings Folder</strong>
        <button type="button" data-action="close-dir-modal">&times;</button>
      </div>
      <div id="dirQuick" style="display:flex;gap:6px;flex-wrap:wrap;"></div>
      <div style="display:flex;gap:8px;align-items:center;">
        <button type="button" id="dirUpBtn" data-action="dir-nav" data-path="">&#8593; Up</button>
        <div id="dirCurrent" class="url-val" style="flex:1;"></div>
      </div>
      <div id="dirList" class="dir-list"></div>
      <div style="display:flex;justify-content:flex-end;gap:8px;">
        <button type="button" data-action="close-dir-modal">Cancel</button>
        <button type="button" class="primary" data-action="choose-dir">Select this folder</button>
      </div>
    </div>
  </div>

  <div id="clipModal" class="modal-bg">
    <div class="modal" style="max-width:480px;">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <strong id="clipModalTitle" style="font-size:0.95rem;">Clip Preview</strong>
        <button type="button" data-action="close-clip-modal">&times;</button>
      </div>
      <div id="clipVariantRow" style="display:none;align-items:center;gap:8px;">
        <label for="clipVariantSel" style="font-size:0.8rem;color:var(--muted);">Clip:</label>
        <select id="clipVariantSel" style="flex:1;"></select>
      </div>
      <video id="clipVideo" controls playsinline style="width:100%;max-height:64vh;background:#000;border-radius:6px;"></video>
      <div id="clipModalMsg" class="meta" style="margin-top:0;"></div>
    </div>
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

    <section class="card">
      <h2>USB Webcams &amp; HDMI Capture Cards (V4L2 Direct Ingest)</h2>
      <div class="form-row">
        <div class="field">
          <label for="usbName">Stream Name</label>
          <input id="usbName" type="text" placeholder="cam_usb" style="width:140px;" />
        </div>
        <div class="field" style="flex:1;min-width:220px;">
          <label for="usbDeviceSel">USB / HDMI Device (<code>/dev/video*</code>)</label>
          <select id="usbDeviceSel" style="width:100%;">
            <option value="/dev/video0">/dev/video0</option>
          </select>
        </div>
        <div class="field">
          <label for="usbSize">Resolution</label>
          <select id="usbSize">
            <option value="1920x1080" selected>1920x1080</option>
            <option value="1280x720">1280x720</option>
            <option value="640x480">640x480</option>
          </select>
        </div>
        <div class="field">
          <label for="usbFps">FPS</label>
          <select id="usbFps">
            <option value="30" selected>30</option>
            <option value="60">60</option>
            <option value="25">25</option>
          </select>
        </div>
        <div class="field">
          <label for="usbFmt">Format</label>
          <select id="usbFmt">
            <option value="mjpeg" selected>mjpeg</option>
            <option value="yuyv">yuyv</option>
            <option value="auto">auto</option>
          </select>
        </div>
        <div class="field">
          <label for="usbEnc">Encoder</label>
          <select id="usbEnc">
            <option value="auto" selected>auto (VA-API/NVENC/CPU)</option>
            <option value="vaapi">vaapi (Intel/AMD)</option>
            <option value="nvenc">nvenc (NVIDIA)</option>
            <option value="cpu">cpu (x264/openh264)</option>
          </select>
        </div>
        <div class="field" style="min-width:190px;">
          <label for="usbAudioSel">Audio (PipeWire / Mic)</label>
          <select id="usbAudioSel" style="width:100%;">
            <option value="default" selected>Default Mic (PipeWire)</option>
            <option value="none">None (video only)</option>
          </select>
        </div>
        <button type="button" class="primary" data-action="add-usb">Add &amp; Start</button>
      </div>
      <div class="meta">Pushes directly into Trilby Hub (<code>rtsp://127.0.0.1:8554/&lt;name&gt;</code>) without opening OBS — ready for REC, Multiview, and Multistream.</div>
      <div id="usbMsg" class="msg"></div>
      <div id="usbArea" class="empty" style="margin-top:10px;">No USB/HDMI capture feeds configured yet.</div>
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
  },

  async addMarker(payload) {
    if (MODE === "cockpit") {
      const args = [
        "hub", "mark", payload.stream, payload.label || "",
        "--pre-roll", String(payload.pre_roll ?? 15),
        "--duration", String(payload.duration ?? 30)
      ];
      const r = await runCockpitCli(args);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/markers/add", payload);
  },

  async removeMarker(id) {
    if (MODE === "cockpit") {
      const r = await runCockpitCli(["hub", "markers", "--remove", id]);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/markers/remove", { id });
  },

  async clearMarkers() {
    if (MODE === "cockpit") {
      const r = await runCockpitCli(["hub", "markers", "--clear"]);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/markers/clear", {});
  },

  async renderMarker(id, layout, subs, cleanAudio) {
    if (MODE === "cockpit") {
      const args = ["hub", "clip", id, "--layout", layout || "crop"];
      if (subs) args.push("--subs");
      if (cleanAudio) args.push("--clean-audio");
      const r = await runCockpitCli(args);
      return { ok: r.ok, output_file: null, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/markers/render", {
      id,
      layout: layout || "crop",
      subs: Boolean(subs),
      clean_audio: Boolean(cleanAudio)
    });
  },

  async transcribeMarker(id) {
    if (MODE === "cockpit") {
      const r = await runCockpitCli(["hub", "transcribe", id]);
      return { ok: r.ok, transcript_file: null, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/markers/transcribe", { id });
  },

  async listDirs(path) {
    if (MODE === "cockpit") {
      const args = path ? ["hub", "ls-dirs", path] : ["hub", "ls-dirs"];
      const r = await runCockpitCli(args);
      if (!r.ok) throw new Error(r.err || r.out || "Failed to list directories.");
      return JSON.parse(r.out);
    }
    const q = path ? `?path=${encodeURIComponent(path)}` : "";
    const res = await fetch(`/api/fs/list${q}`, { headers: { "X-Trilby-Token": CSRF_TOKEN } });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  },

  async setRecordingsDir(path) {
    if (MODE === "cockpit") {
      const r = await runCockpitCli(["hub", "recordings-dir", path]);
      return { ok: r.ok, message: r.out, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/recordings-dir", { path });
  },

  async addUsb(payload) {
    if (MODE === "cockpit") {
      const args = [
        "hub", "add-usb", payload.name, payload.device,
        "--size", payload.size || "1920x1080",
        "--fps", String(payload.fps || 30),
        "--format", payload.input_format || "mjpeg",
        "--encoder", payload.encoder || "auto",
        "--audio", payload.audio || "none",
        "--start"
      ];
      const r = await runCockpitCli(args);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost("/api/usb/add", { ...payload, start: true });
  },

  async usbAction(action, name) {
    if (MODE === "cockpit") {
      const r = await runCockpitCli(["hub", "usb", action, name]);
      return { ok: r.ok, error: r.ok ? null : (r.out || r.err) };
    }
    return await httpPost(`/api/usb/${action}`, { name });
  }
};

function fmtElapsed(sinceEpoch) {
  if (!sinceEpoch || !Number.isFinite(Number(sinceEpoch))) return "";
  const total = Math.max(0, Math.floor(Date.now() / 1000 - Number(sinceEpoch)));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = n => String(n).padStart(2, "0");
  return `${pad(h)}:${pad(m)}:${pad(s)}`;
}

function tickTimers() {
  document.querySelectorAll(".live-timer[data-since]").forEach(el => {
    const since = Number(el.dataset.since);
    if (!since) return;
    const prefix = el.dataset.prefix || "";
    el.textContent = prefix + fmtElapsed(since);
  });
}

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
        const isReconn = Boolean(r.running && r.status === "reconnecting");
        const dotCls = isReconn ? "warn" : (r.running ? "rec" : "");
        const stateTxt = isReconn
          ? `RECONNECTING (#${r.restarts || 1})`
          : (r.running ? "STREAMING" : "STOPPED");
        const timerSpan = (r.running && r.started_at)
          ? ` <span class="timer live-timer" data-since="${esc(r.started_at)}">${esc(fmtElapsed(r.started_at))}</span>`
          : "";
        return `<tr>
          <td><strong>${esc(r.name)}</strong></td>
          <td><span class="badge"><span class="dot ${dotCls}"></span>${stateTxt}${timerSpan}</span></td>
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

function renderUsb(data) {
  const sel = document.getElementById("usbDeviceSel");
  const devs = (data && data.usb_devices) ? data.usb_devices : [];
  if (sel && devs.length && document.activeElement !== sel) {
    const prevVal = sel.value;
    const opts = devs.map(d => `<option value="${esc(d.device)}">${esc(d.device)} — ${esc(d.name)}</option>`).join("");
    if (sel.dataset.sig !== opts) {
      sel.dataset.sig = opts;
      sel.innerHTML = opts;
      if (devs.some(d => d.device === prevVal)) sel.value = prevVal;
    }
  }
  const aSel = document.getElementById("usbAudioSel");
  const aDevs = (data && data.usb_audio_sources) ? data.usb_audio_sources : [];
  if (aSel && aDevs.length && document.activeElement !== aSel) {
    const prevA = aSel.value;
    const aOpts = aDevs.map(a => `<option value="${esc(a.id)}">${esc(a.name)}</option>`).join("");
    if (aSel.dataset.sig !== aOpts) {
      aSel.dataset.sig = aOpts;
      aSel.innerHTML = aOpts;
      if (aDevs.some(a => a.id === prevA)) aSel.value = prevA;
      else aSel.value = "default";
    }
  }
  const area = document.getElementById("usbArea");
  if (!area) return;
  const items = (data && data.usb_sources) ? data.usb_sources : [];
  if (!items.length) {
    area.innerHTML = `<div class="empty">No USB/HDMI capture feeds configured yet.</div>`;
    return;
  }
  area.innerHTML = `<table>
    <thead><tr><th>Stream</th><th>State</th><th>Device</th><th>Profile</th><th>Actions</th></tr></thead>
    <tbody>
      ${items.map(u => {
        const btn = u.running
          ? `<button type="button" class="rec-on" data-action="usb-op" data-op="stop" data-name="${esc(u.name)}">STOP</button>`
          : `<button type="button" class="ok-btn" data-action="usb-op" data-op="start" data-name="${esc(u.name)}">START</button>`;
        const stateTxt = u.running ? `LIVE (${u.encoder_active || u.encoder})` : "STOPPED";
        return `<tr>
          <td><strong>${esc(u.name)}</strong></td>
          <td><span class="badge"><span class="dot ${u.running ? "on" : ""}"></span>${esc(stateTxt)}</span></td>
          <td style="font-family:ui-monospace,monospace;font-size:0.8rem;">${esc(u.device)}</td>
          <td>${esc(u.size)} @ ${u.fps}fps (${esc(u.input_format)})</td>
          <td style="display:flex;gap:6px;">
            ${btn}
            <button type="button" class="danger" data-action="usb-op" data-op="remove" data-name="${esc(u.name)}">Remove</button>
          </td>
        </tr>`;
      }).join("")}
    </tbody>
  </table>`;
}

function renderMarkers(data) {
  const area = document.getElementById("markersArea");
  if (!area) return;
  const items = (data && data.markers) ? data.markers : [];
  if (!items.length) {
    area.innerHTML = `<div class="empty">No cue markers yet. Click <strong>&#9733; Mark</strong> during a recording to bookmark moments for <code>trilby clip</code>.</div>`;
    return;
  }
  area.innerHTML = `<table>
    <thead><tr><th>Time</th><th>Stream</th><th>Note</th><th>Recording Block</th><th>Actions</th></tr></thead>
    <tbody>
      ${items.map(m => {
        const fname = m.file ? m.file.split("/").pop() : "No active fMP4";
        const rangeInfo = (m.clip_start !== null && m.clip_start !== undefined)
          ? `start ${m.clip_start}s · ${m.duration}s (-${m.pre_roll}s pre-roll)`
          : "timestamp only";
        const copyBtn = m.clip_cmd
          ? `<button type="button" data-action="copy" data-copy="${esc(m.clip_cmd)}">Copy CLI</button>`
          : "";
        const renderBtn = m.file
          ? `<button type="button" class="ok-btn" data-action="render-marker" data-id="${esc(m.id)}">Render Clip</button>`
          : `<button type="button" disabled style="opacity:0.45;">No file</button>`;
        const hasRendered = Boolean((m.rendered_files && m.rendered_files.length) || m.rendered_file);
        const previewBtn = hasRendered
          ? `<button type="button" class="webrtc-btn" data-action="preview-marker" data-id="${esc(m.id)}">&#9654; Preview</button>`
          : "";
        const trBtn = m.file
          ? `<button type="button" data-action="transcribe-marker" data-id="${esc(m.id)}">Transcribe</button>`
          : "";
        const filesList = (m.rendered_files && m.rendered_files.length)
          ? m.rendered_files.map(p => p.split("/").pop()).join(" · ")
          : (m.rendered_file ? m.rendered_file.split("/").pop() : "");
        const renderedInfo = filesList
          ? `<div class="meta" style="color:var(--ok);margin-top:2px;">Clips: ${esc(filesList)}</div>`
          : "";
        const trInfo = m.transcript_file
          ? `<div class="meta" style="color:#93c5fd;margin-top:2px;">Transcript: ${esc(m.transcript_file.split("/").pop())}</div>`
          : "";
        return `<tr>
          <td><strong>${esc(m.offset_fmt || "—")}</strong><div class="meta" style="margin-top:2px;">${esc(m.created_iso)}</div></td>
          <td><strong>${esc(m.stream)}</strong></td>
          <td>${esc(m.label)}</td>
          <td><div style="font-family:ui-monospace,monospace;font-size:0.78rem;">${esc(fname)}</div><div class="meta" style="margin-top:2px;">${esc(rangeInfo)}</div>${renderedInfo}${trInfo}</td>
          <td style="display:flex;gap:6px;flex-wrap:wrap;">
            ${renderBtn}
            ${previewBtn}
            ${trBtn}
            ${copyBtn}
            <button type="button" class="danger" data-action="remove-marker" data-id="${esc(m.id)}">&times;</button>
          </td>
        </tr>`;
      }).join("")}
    </tbody>
  </table>`;
}

async function pollStatus() {
  if (pollInFlight) return;
  pollInFlight = true;
  try {
    const data = await Transport.getStatus();
    lastStatus = data;

    const dot = document.getElementById("hubDot");
    const st = document.getElementById("hubState");
    const upEl = document.getElementById("hubUptime");
    const toggleBtn = document.getElementById("hubToggleBtn");
    const meta = document.getElementById("metaLine");
    const recInput = document.getElementById("recDirInput");

    if (data.online) {
      dot.className = "dot on";
      st.textContent = "Trilby Hub is ONLINE";
      if (upEl) {
        if (data.hub_started_at) {
          upEl.dataset.since = String(data.hub_started_at);
          upEl.dataset.prefix = " · ";
          upEl.textContent = " · " + fmtElapsed(data.hub_started_at);
          upEl.style.display = "inline";
        } else {
          upEl.style.display = "none";
        }
      }
      if (toggleBtn) {
        toggleBtn.textContent = "Stop Hub";
        toggleBtn.className = "danger";
        toggleBtn.dataset.arg = "stop";
      }
      meta.textContent = `LAN: ${data.lan_ip}` + (data.tailscale_ip ? ` · Tailscale: ${data.tailscale_ip}` : "") + ` · API: ${data.api_base}`;
    } else {
      dot.className = "dot";
      st.textContent = "Trilby Hub OFFLINE";
      if (upEl) {
        upEl.removeAttribute("data-since");
        upEl.style.display = "none";
      }
      if (toggleBtn) {
        toggleBtn.textContent = "Start Hub";
        toggleBtn.className = "ok-btn";
        toggleBtn.dataset.arg = "up";
      }
      meta.textContent = `MediaMTX offline (${data.error}). Click Start Hub to launch.`;
    }
    if (recInput && data.recordings_dir && document.activeElement !== recInput) {
      recInput.value = data.recordings_dir;
    }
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
              : `<button type="button" class="rec-off" data-action="toggle-rec" data-name="${esc(p.name)}" data-rec="0">&#9679; REC</button>`;
            const prevUrl = `http://${host}:8889/${encodeURIComponent(p.name)}`;
            const hlsUrl = `http://${host}:8888/${encodeURIComponent(p.name)}`;
            const since = p.recording ? (p.rec_started_at || p.ready_at) : (p.ready ? p.ready_at : null);
            const tSpan = since
              ? ` <span class="timer live-timer" data-since="${esc(since)}">${esc(fmtElapsed(since))}</span>`
              : "";
            return `<tr>
              <td><strong>${esc(p.name)}</strong></td>
              <td><span class="badge"><span class="dot ${p.recording ? "rec" : (p.ready ? "on" : "")}"></span>${p.recording ? "REC" : (p.ready ? "LIVE" : "IDLE")}${tSpan}</span></td>
              <td>${esc(p.source_type)}</td>
              <td>${mb} MB</td>
              <td>${p.readers_count}</td>
              <td style="display:flex;gap:6px;flex-wrap:wrap;">
                ${recBtn}
                ${(() => {
                  const isFlashing = Date.now() < (markFlashUntil["stream:" + p.name] || 0);
                  return isFlashing
                    ? `<button type="button" class="mark-row-btn mark-flash" data-action="quick-mark" data-name="${esc(p.name)}">&#10003; Marked</button>`
                    : `<button type="button" class="mark-row-btn" data-action="quick-mark" data-name="${esc(p.name)}"><span class="star-ico">&#9733;</span> Mark</button>`;
                })()}
                <button type="button" class="webrtc-btn" data-action="open-url" data-url="${esc(prevUrl)}">WebRTC</button>
                <button type="button" class="hls-btn" data-action="open-url" data-url="${esc(hlsUrl)}">HLS</button>
              </td>
            </tr>`;
          }).join("")}
        </tbody>
      </table>`;
    }
    if (data.online && Array.isArray(data.paths) && data.paths.length) {
      const mkInp = document.getElementById("mkStream");
      if (mkInp && document.activeElement !== mkInp) {
        const cur = (mkInp.value || "").trim();
        const names = data.paths.map(p => p.name);
        if (!cur || !names.includes(cur)) {
          const recPath = data.paths.find(p => p.recording);
          mkInp.value = recPath ? recPath.name : data.paths[0].name;
        }
      }
    }
    refreshUrls();
    renderMarkers(data);
    renderRelays(data);
    renderCameras(data);
    renderUsb(data);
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

let browseCurrentPath = "";
async function loadDirModal(path) {
  const modal = document.getElementById("dirModal");
  const curEl = document.getElementById("dirCurrent");
  const listEl = document.getElementById("dirList");
  const quickEl = document.getElementById("dirQuick");
  const upBtn = document.getElementById("dirUpBtn");
  if (!modal) return;
  modal.classList.add("open");
  listEl.innerHTML = `<div class="empty" style="padding:12px;">Loading folders...</div>`;
  try {
    const data = await Transport.listDirs(path);
    browseCurrentPath = data.path;
    curEl.textContent = data.path;
    upBtn.disabled = !data.parent;
    upBtn.dataset.path = data.parent || "";
    quickEl.innerHTML = (data.quick || []).map(q =>
      `<button type="button" style="font-size:0.76rem;padding:4px 8px;" data-action="dir-nav" data-path="${esc(q.path)}">${esc(q.name)}</button>`
    ).join("");
    if (!data.dirs || !data.dirs.length) {
      listEl.innerHTML = `<div class="empty" style="padding:12px;">No subfolders here.</div>`;
    } else {
      listEl.innerHTML = data.dirs.map(d =>
        `<button type="button" class="dir-item" data-action="dir-nav" data-path="${esc(d.path)}">&#128193; ${esc(d.name)}</button>`
      ).join("");
    }
  } catch (e) {
    listEl.innerHTML = `<div class="msg err" style="padding:12px;">${esc(e.message || String(e))}</div>`;
  }
}

const MARK_FLASH_MS = 900;
const markFlashUntil = Object.create(null);

function triggerMarkFlash(flashKey, btn) {
  markFlashUntil[flashKey] = Date.now() + MARK_FLASH_MS;
  if (btn) {
    btn.classList.add("mark-flash");
    btn.textContent = "\u2713 Marked";
  }
  setTimeout(() => {
    if (Date.now() < (markFlashUntil[flashKey] || 0)) return;
    delete markFlashUntil[flashKey];
    if (flashKey === "bottom") {
      const b = document.querySelector('button[data-action="add-marker"]');
      if (b) {
        b.classList.remove("mark-flash");
        b.innerHTML = `<span class="star-ico">&#9733;</span> Mark Now`;
      }
    } else {
      const streamName = flashKey.slice("stream:".length);
      document.querySelectorAll('button[data-action="quick-mark"]').forEach(b => {
        if (b.dataset.name === streamName) {
          b.classList.remove("mark-flash");
          b.innerHTML = `<span class="star-ico">&#9733;</span> Mark`;
        }
      });
    }
  }, MARK_FLASH_MS);
}

let activeClipBlobUrl = null;
let previewMarkerId = "";

function closeClipModal() {
  const modal = document.getElementById("clipModal");
  const vid = document.getElementById("clipVideo");
  if (vid) {
    vid.pause();
    vid.removeAttribute("src");
    vid.load();
  }
  if (activeClipBlobUrl) {
    URL.revokeObjectURL(activeClipBlobUrl);
    activeClipBlobUrl = null;
  }
  if (modal) modal.classList.remove("open");
}

async function loadClipVideo(markerId, fullPath) {
  const vid = document.getElementById("clipVideo");
  const msg = document.getElementById("clipModalMsg");
  if (!vid || !fullPath) return;
  if (activeClipBlobUrl) {
    URL.revokeObjectURL(activeClipBlobUrl);
    activeClipBlobUrl = null;
  }
  const fname = fullPath.split("/").pop();
  if (msg) msg.textContent = `Loading ${fname}...`;
  try {
    if (MODE === "cockpit" && typeof cockpit !== "undefined") {
      const fh = cockpit.file(fullPath, { binary: true });
      const data = await fh.read();
      fh.close();
      if (!data) throw new Error("Could not read clip file.");
      const blob = new Blob([data], { type: "video/mp4" });
      activeClipBlobUrl = URL.createObjectURL(blob);
      vid.src = activeClipBlobUrl;
    } else {
      vid.src = `/api/clips/stream?id=${encodeURIComponent(markerId)}&file=${encodeURIComponent(fname)}&token=${encodeURIComponent(CSRF_TOKEN)}`;
    }
    if (msg) msg.textContent = fullPath;
    vid.play().catch(() => {});
  } catch (e) {
    if (msg) msg.textContent = `Preview error: ${e.message || e}`;
  }
}

async function openClipModal(markerId) {
  const markers = (lastStatus && lastStatus.markers) ? lastStatus.markers : [];
  const m = markers.find(x => x.id === markerId);
  if (!m) return;
  const files = (m.rendered_files && m.rendered_files.length)
    ? m.rendered_files
    : (m.rendered_file ? [m.rendered_file] : []);
  if (!files.length) return;

  previewMarkerId = markerId;
  const modal = document.getElementById("clipModal");
  const title = document.getElementById("clipModalTitle");
  const row = document.getElementById("clipVariantRow");
  const sel = document.getElementById("clipVariantSel");
  if (title) title.textContent = `Preview · ${m.stream} (${m.label})`;
  if (sel && row) {
    sel.innerHTML = files.map(p => `<option value="${esc(p)}">${esc(p.split("/").pop())}</option>`).join("");
    sel.value = files[files.length - 1];
    row.style.display = files.length > 1 ? "flex" : "none";
  }
  if (modal) modal.classList.add("open");
  await loadClipVideo(markerId, files[files.length - 1]);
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
    return;
  }
  if (act === "quick-mark" || act === "add-marker") {
    const stream = act === "quick-mark"
      ? (btn.dataset.name || "cam1")
      : ((document.getElementById("mkStream")?.value || "cam1").trim() || "cam1");
    const label = (document.getElementById("mkLabel")?.value || "").trim();
    const pre_roll = Number(document.getElementById("mkPreRoll")?.value || 15);
    const duration = Number(document.getElementById("mkDur")?.value || 30);
    const msg = document.getElementById("mkMsg");
    if (msg) {
      msg.className = "msg";
      msg.textContent = `Saving cue marker on '${stream}'...`;
    }
    const out = await Transport.addMarker({ stream, label, pre_roll, duration });
    if (msg) {
      msg.className = out.ok ? "msg ok" : "msg err";
      msg.textContent = out.ok ? `Marker saved on '${stream}'.` : (out.error || "Failed to save marker.");
    }
    if (out.ok) {
      const flashKey = act === "quick-mark" ? `stream:${stream}` : "bottom";
      triggerMarkFlash(flashKey, btn);
      if (document.getElementById("mkLabel")) {
        document.getElementById("mkLabel").value = "";
      }
    }
    await pollStatus();
    return;
  }
  if (act === "remove-marker") {
    const id = btn.dataset.id;
    if (!id) return;
    await Transport.removeMarker(id);
    await pollStatus();
    return;
  }
  if (act === "clear-markers") {
    if (!confirm("Clear all saved cue markers?")) return;
    await Transport.clearMarkers();
    await pollStatus();
    return;
  }
  if (act === "render-marker") {
    const id = btn.dataset.id;
    if (!id) return;
    const layout = document.getElementById("mkLayout")?.value || "crop";
    const subs = Boolean(document.getElementById("mkSubs")?.checked);
    const cleanAudio = Boolean(document.getElementById("mkClean")?.checked);
    const msg = document.getElementById("mkMsg");
    const oldText = btn.textContent;
    btn.disabled = true;
    btn.textContent = (subs || cleanAudio) ? "Rendering (AI)..." : "Rendering...";
    const tags = [layout, subs ? "subs" : "", cleanAudio ? "clean" : ""].filter(Boolean).join(" + ");
    if (msg) {
      msg.className = "msg";
      msg.textContent = `Rendering 9:16 (${tags}) clip for marker ${id}...`;
    }
    try {
      const out = await Transport.renderMarker(id, layout, subs, cleanAudio);
      if (msg) {
        msg.className = out.ok ? "msg ok" : "msg err";
        msg.textContent = out.ok
          ? (out.output_file ? `Clip rendered: ${out.output_file}` : `Clip rendered (${tags}) for marker ${id}.`)
          : (out.error || "Failed to render clip.");
      }
      await pollStatus();
    } catch (e) {
      if (msg) { msg.className = "msg err"; msg.textContent = `Render error: ${e.message || e}`; }
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
    return;
  }
  if (act === "preview-marker") {
    const id = btn.dataset.id;
    if (id) await openClipModal(id);
    return;
  }
  if (act === "close-clip-modal") {
    closeClipModal();
    return;
  }
  if (act === "transcribe-marker") {
    const id = btn.dataset.id;
    if (!id) return;
    const msg = document.getElementById("mkMsg");
    const oldText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Transcribing...";
    if (msg) {
      msg.className = "msg";
      msg.textContent = `Transcribing segment for marker ${id} (generating .srt, .ass, .json)...`;
    }
    try {
      const out = await Transport.transcribeMarker(id);
      if (msg) {
        msg.className = out.ok ? "msg ok" : "msg err";
        msg.textContent = out.ok
          ? (out.transcript_file ? `Transcript saved: ${out.transcript_file}` : `Transcript saved for marker ${id}.`)
          : (out.error || "Failed to transcribe marker.");
      }
      await pollStatus();
    } catch (e) {
      if (msg) { msg.className = "msg err"; msg.textContent = `Transcribe error: ${e.message || e}`; }
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
    return;
  }
  if (act === "browse-rec-dir") {
    const cur = (document.getElementById("recDirInput")?.value || "").trim();
    await loadDirModal(cur);
    return;
  }
  if (act === "dir-nav") {
    const p = btn.dataset.path;
    if (p) await loadDirModal(p);
    return;
  }
  if (act === "close-dir-modal") {
    document.getElementById("dirModal")?.classList.remove("open");
    return;
  }
  if (act === "choose-dir") {
    const inp = document.getElementById("recDirInput");
    if (inp && browseCurrentPath) inp.value = browseCurrentPath;
    document.getElementById("dirModal")?.classList.remove("open");
    return;
  }
  if (act === "save-rec-dir") {
    const inp = document.getElementById("recDirInput");
    const msg = document.getElementById("recDirMsg");
    const val = (inp?.value || "").trim();
    if (!val) {
      if (msg) { msg.className = "msg err"; msg.textContent = "Please enter a folder path."; }
      return;
    }
    btn.disabled = true;
    if (msg) { msg.className = "msg"; msg.textContent = "Saving recordings folder..."; }
    try {
      const out = await Transport.setRecordingsDir(val);
      if (msg) {
        msg.className = out.ok ? "msg ok" : "msg err";
        msg.textContent = out.ok ? (out.message || `Saved: ${val}`) : (out.error || "Failed to save folder.");
      }
      await pollStatus();
    } finally {
      btn.disabled = false;
    }
    return;
  }
  if (act === "add-usb") {
    const msg = document.getElementById("usbMsg");
    const name = (document.getElementById("usbName")?.value || "").trim();
    const device = (document.getElementById("usbDeviceSel")?.value || "").trim();
    const size = document.getElementById("usbSize")?.value || "1920x1080";
    const fps = Number(document.getElementById("usbFps")?.value || 30);
    const input_format = document.getElementById("usbFmt")?.value || "mjpeg";
    const encoder = document.getElementById("usbEnc")?.value || "auto";
    const audio = document.getElementById("usbAudioSel")?.value || "none";
    if (!name || !device) {
      if (msg) { msg.className = "msg err"; msg.textContent = "Please provide a Stream Name and select a USB/HDMI device."; }
      return;
    }
    btn.disabled = true;
    if (msg) { msg.className = "msg"; msg.textContent = `Starting USB capture '${name}' (${device})...`; }
    try {
      const out = await Transport.addUsb({ name, device, size, fps, input_format, encoder, audio });
      if (msg) {
        msg.className = out.ok ? "msg ok" : "msg err";
        msg.textContent = out.ok ? `USB capture '${name}' is LIVE.` : (out.error || "Failed to start USB capture.");
      }
      if (out.ok && document.getElementById("usbName")) document.getElementById("usbName").value = "";
      await pollStatus();
    } finally {
      btn.disabled = false;
    }
    return;
  }
  if (act === "usb-op") {
    const op = btn.dataset.op;
    const name = btn.dataset.name;
    if (op === "remove" && !confirm(`Remove USB capture '${name}'?`)) return;
    const msg = document.getElementById("usbMsg");
    if (msg) { msg.className = "msg"; msg.textContent = `${op} '${name}'...`; }
    const out = await Transport.usbAction(op, name);
    if (msg) {
      msg.className = out.ok ? "msg ok" : "msg err";
      msg.textContent = out.ok ? `USB '${name}': ${op} OK.` : (out.error || `Failed to ${op} '${name}'.`);
    }
    await pollStatus();
  }
});

document.getElementById("camName")?.addEventListener("input", refreshUrls);
document.getElementById("clipVariantSel")?.addEventListener("change", (ev) => {
  if (previewMarkerId && ev.target.value) loadClipVideo(previewMarkerId, ev.target.value);
});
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

setInterval(tickTimers, 1000);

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
