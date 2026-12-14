"""Real-time PipeWire virtual clean microphone powered by DeepFilterNet LADSPA."""

from __future__ import annotations

import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import urllib.request

TRILBY_DATA_DIR = Path(
    os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
) / "trilby"
LADSPA_DIR = TRILBY_DATA_DIR / "ladspa"
LADSPA_SO = LADSPA_DIR / "libdeep_filter_ladspa.so"

PIPEWIRE_CONF_DIR = Path(
    os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")
) / "pipewire" / "pipewire.conf.d"
PIPEWIRE_CONF_FILE = PIPEWIRE_CONF_DIR / "99-trilby-clean-mic.conf"

NODE_DESCRIPTION = "Trilby Clean Mic"

_LADSPA_URLS = {
    "x86_64": (
        "https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/"
        "libdeep_filter_ladspa-0.5.6-x86_64-unknown-linux-gnu.so"
    ),
    "aarch64": (
        "https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/"
        "libdeep_filter_ladspa-0.5.6-aarch64-unknown-linux-gnu.so"
    ),
}


def _render_pipewire_conf(plugin_path: Path, atten_lim: int) -> str:
    return (
        "# Managed by Trilby (`trilby mic on` / `trilby mic off`)\n"
        "context.modules = [\n"
        "  {\n"
        "    name = libpipewire-module-filter-chain\n"
        "    args = {\n"
        f'      node.description = "{NODE_DESCRIPTION}"\n'
        f'      media.name       = "{NODE_DESCRIPTION}"\n'
        "      filter.graph = {\n"
        "        nodes = [\n"
        "          {\n"
        "            type   = ladspa\n"
        '            name   = "DeepFilter Mono"\n'
        f'            plugin = "{plugin_path}"\n'
        "            label  = deep_filter_mono\n"
        "            control = {\n"
        f'              "Attenuation Limit (dB)" = {atten_lim}\n'
        "            }\n"
        "          }\n"
        "        ]\n"
        "      }\n"
        "      audio.rate     = 48000\n"
        "      audio.position = [ MONO ]\n"
        "      capture.props  = {\n"
        '        node.name        = "trilby_clean_mic_in"\n'
        f'        node.description = "{NODE_DESCRIPTION} (Input)"\n'
        "        node.passive     = true\n"
        "      }\n"
        "      playback.props = {\n"
        '        node.name        = "trilby_clean_mic"\n'
        f'        node.description = "{NODE_DESCRIPTION}"\n'
        "        media.class      = Audio/Source\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "]\n"
    )


def install_mic_plugin() -> int:
    """Download the DeepFilterNet LADSPA plugin (.so) for PipeWire."""
    arch = platform.machine()
    url = _LADSPA_URLS.get(arch)
    if not url:
        print(f"ERROR: Unsupported architecture '{arch}' for DeepFilterNet LADSPA.", file=sys.stderr)
        return 1

    LADSPA_DIR.mkdir(parents=True, exist_ok=True)
    print(f"==> Downloading DeepFilterNet LADSPA plugin v0.5.6 ({arch})...")
    try:
        urllib.request.urlretrieve(url, LADSPA_SO)
    except Exception as exc:
        print(f"ERROR downloading LADSPA plugin: {exc}", file=sys.stderr)
        return 1
    print(f"Plugin installed at: {LADSPA_SO}")
    return 0


def _restart_pipewire() -> bool:
    if not shutil.which("systemctl"):
        return False
    res = subprocess.run(
        ["systemctl", "--user", "restart", "pipewire", "pipewire-pulse", "wireplumber"],
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode == 0


def mic_on(atten_lim: int = 85) -> int:
    """Enable the real-time 'Trilby Clean Mic' virtual PipeWire source."""
    if not LADSPA_SO.is_file():
        rc = install_mic_plugin()
        if rc != 0:
            return rc

    PIPEWIRE_CONF_DIR.mkdir(parents=True, exist_ok=True)
    PIPEWIRE_CONF_FILE.write_text(_render_pipewire_conf(LADSPA_SO, atten_lim), encoding="utf-8")
    print(f"==> PipeWire filter config written to: {PIPEWIRE_CONF_FILE} (attenuation limit: {atten_lim} dB)")

    if _restart_pipewire():
        print(f"Active! Select '{NODE_DESCRIPTION}' as your microphone in OBS, GNOME Sound Settings, Discord or Zoom.")
    else:
        print(
            "Config written, but could not restart PipeWire automatically.\n"
            "Run in your terminal:\n"
            "  systemctl --user restart pipewire pipewire-pulse"
        )
    return 0


def mic_off() -> int:
    """Disable and remove the 'Trilby Clean Mic' PipeWire filter config."""
    if PIPEWIRE_CONF_FILE.is_file():
        PIPEWIRE_CONF_FILE.unlink()
        print(f"==> Removed: {PIPEWIRE_CONF_FILE}")
    else:
        print("Trilby Clean Mic is already disabled.")
        return 0

    if _restart_pipewire():
        print("PipeWire restarted. Virtual microphone disabled.")
    else:
        print(
            "Config removed. Restart PipeWire to apply:\n"
            "  systemctl --user restart pipewire pipewire-pulse"
        )
    return 0


def mic_status() -> int:
    """Display installation and live PipeWire status of Trilby Clean Mic."""
    has_so = LADSPA_SO.is_file()
    has_conf = PIPEWIRE_CONF_FILE.is_file()

    live_found = False
    if shutil.which("pactl"):
        res = subprocess.run(["pactl", "list", "sources", "short"], capture_output=True, text=True, check=False)
        if res.returncode == 0 and "trilby_clean_mic" in res.stdout:
            live_found = True

    print(f"LADSPA plugin:   {'OK (' + str(LADSPA_SO) + ')' if has_so else 'not installed (run: trilby mic install)'}")
    print(f"PipeWire config: {'enabled (' + str(PIPEWIRE_CONF_FILE) + ')' if has_conf else 'disabled'}")
    print(f"Live source:     {'ACTIVE (trilby_clean_mic -> ' + NODE_DESCRIPTION + ')' if live_found else 'inactive'}")
    return 0
