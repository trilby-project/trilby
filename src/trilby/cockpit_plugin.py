"""Native Fedora / RHEL Cockpit plugin for Trilby Hub.

Installs a self-contained Cockpit package (`manifest.json` + `index.html` + `studio.js`) into:
  - User scope (no sudo required): ~/.local/share/cockpit/trilby-hub/
  - System scope (--system / RPM): /usr/share/cockpit/trilby-hub/

Shares the unified XSS-safe frontend from `trilby.hub.ui_assets` with strict
`script-src 'self'` Content-Security-Policy (zero inline JavaScript).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from trilby.hub.ui_assets import render_studio_html, render_studio_js

USER_COCKPIT_DIR = (
    Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    / "cockpit"
    / "trilby-hub"
)
SYSTEM_COCKPIT_DIR = Path("/usr/share/cockpit/trilby-hub")


def render_cockpit_manifest() -> str:
    """Return Cockpit package manifest.json with strict `script-src 'self'` CSP."""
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
                            "multistream",
                            "streaming",
                        ]
                    }
                ],
            }
        },
        "content-security-policy": (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "frame-src http: https:; "
            "media-src 'self' blob:; "
            "connect-src 'self' ws: wss: http: https:;"
        ),
    }
    return json.dumps(manifest, indent=2) + "\n"


def render_cockpit_html() -> str:
    """Return the native Cockpit index.html application for Trilby Hub."""
    return render_studio_html(mode="cockpit")


def render_cockpit_js() -> str:
    """Return externalized studio.js for Cockpit."""
    return render_studio_js()


def cockpit_install(system: bool = False, target_dir: Path | None = None) -> int:
    """Install the native Trilby Hub Cockpit plugin."""
    dest = target_dir or (SYSTEM_COCKPIT_DIR if system else USER_COCKPIT_DIR)
    try:
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "manifest.json").write_text(render_cockpit_manifest(), encoding="utf-8")
        (dest / "index.html").write_text(render_cockpit_html(), encoding="utf-8")
        (dest / "studio.js").write_text(render_cockpit_js(), encoding="utf-8")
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
