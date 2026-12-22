"""Real-time PipeWire virtual clean microphone powered by DeepFilterNet LADSPA.

Supports optional native PipeWire biquad EQ tone presets chained after DeepFilterNet:
  - raw:   DeepFilterNet noise suppression only (default).
  - warm:  gentle low-end body (+3.0 dB @ 135 Hz) + 75 Hz highpass.
  - radio: Shure SM7B-inspired broadcast curve (80 Hz HPF, +4.5 dB @ 130 Hz body,
           -2.0 dB @ 380 Hz de-mud, +1.8 dB @ 3 kHz presence, -2.5 dB @ 6 kHz silky roll-off).
"""

from __future__ import annotations

import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

from trilby.encoders import download_verified_binary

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

_LADSPA_SHA256 = {
    "x86_64": "2ca3205c2911d389604a826a240e745597d50252b5cab81c8248252b335e2236",
}
# Each EQ stage: (node_name, pipewire_builtin_label, control_dict)
_EQ_PRESETS: dict[str, list[tuple[str, str, dict[str, float]]]] = {
    "raw": [],
    "warm": [
        ("eq_hp", "bq_highpass", {"Freq": 75.0, "Q": 0.707}),
        ("eq_body", "bq_peaking", {"Freq": 135.0, "Q": 0.9, "Gain": 3.0}),
        ("eq_air", "bq_highshelf", {"Freq": 6000.0, "Q": 0.707, "Gain": -1.2}),
    ],
    "radio": [
        ("eq_hp", "bq_highpass", {"Freq": 80.0, "Q": 0.707}),
        ("eq_body", "bq_peaking", {"Freq": 130.0, "Q": 0.9, "Gain": 4.5}),
        ("eq_mud", "bq_peaking", {"Freq": 380.0, "Q": 1.2, "Gain": -2.0}),
        ("eq_pres", "bq_peaking", {"Freq": 3000.0, "Q": 1.0, "Gain": 1.8}),
        ("eq_air", "bq_highshelf", {"Freq": 6000.0, "Q": 0.707, "Gain": -2.5}),
    ],
}


def _render_pipewire_conf(plugin_path: Path, atten_lim: int, tone: str = "raw") -> str:
    eq_nodes = _EQ_PRESETS.get(tone, [])

    nodes_blocks = [
        "          {\n"
        "            type   = ladspa\n"
        '            name   = "DeepFilter Mono"\n'
        f'            plugin = "{plugin_path}"\n'
        "            label  = deep_filter_mono\n"
        "            control = {\n"
        f'              "Attenuation Limit (dB)" = {atten_lim}\n'
        "            }\n"
        "          }"
    ]

    for node_name, label, ctrl in eq_nodes:
        ctrl_lines = "\n".join(f'              "{k}" = {v}' for k, v in ctrl.items())
        nodes_blocks.append(
            "          {\n"
            "            type  = builtin\n"
            f'            name  = "{node_name}"\n'
            f"            label = {label}\n"
            "            control = {\n"
            f"{ctrl_lines}\n"
            "            }\n"
            "          }"
        )

    nodes_str = "\n".join(nodes_blocks)

    graph_extra = ""
    if eq_nodes:
        link_lines = [
            f'          {{ output = "DeepFilter Mono:Audio Out" input = "{eq_nodes[0][0]}:In" }}'
        ]
        for idx in range(len(eq_nodes) - 1):
            link_lines.append(
                f'          {{ output = "{eq_nodes[idx][0]}:Out" input = "{eq_nodes[idx + 1][0]}:In" }}'
            )
        last_node = eq_nodes[-1][0]
        graph_extra = (
            "        links = [\n"
            + "\n".join(link_lines)
            + "\n        ]\n"
            '        inputs  = [ "DeepFilter Mono:Audio In" ]\n'
            f'        outputs = [ "{last_node}:Out" ]\n'
        )

    return (
        f"# Managed by Trilby (`trilby mic on --tone {tone}` / `trilby mic off`)\n"
        "context.modules = [\n"
        "  {\n"
        "    name = libpipewire-module-filter-chain\n"
        "    args = {\n"
        f'      node.description = "{NODE_DESCRIPTION}"\n'
        f'      media.name       = "{NODE_DESCRIPTION}"\n'
        "      filter.graph = {\n"
        "        nodes = [\n"
        f"{nodes_str}\n"
        "        ]\n"
        f"{graph_extra}"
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
    """Download and verify the DeepFilterNet LADSPA plugin (.so) for PipeWire."""
    if platform.system() != "Linux":
        print("ERROR: 'trilby mic' requires Linux + PipeWire.", file=sys.stderr)
        return 1
    arch = platform.machine()
    url = _LADSPA_URLS.get(arch)
    expected_sha = _LADSPA_SHA256.get(arch)
    if not url or not expected_sha:
        print(
            f"ERROR: Verified DeepFilterNet LADSPA binary (with SHA-256) is not available for '{arch}'.",
            file=sys.stderr,
        )
        return 1

    print(f"==> Downloading DeepFilterNet LADSPA plugin v0.5.6 ({arch}, ~50 MB)...")
    try:
        download_verified_binary(
            url,
            LADSPA_SO,
            expected_sha256=expected_sha,
            executable=False,
        )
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


def mic_on(atten_lim: int = 85, tone: str = "raw") -> int:
    """Enable the real-time 'Trilby Clean Mic' virtual PipeWire source."""
    if not LADSPA_SO.is_file():
        rc = install_mic_plugin()
        if rc != 0:
            return rc

    PIPEWIRE_CONF_DIR.mkdir(parents=True, exist_ok=True)
    PIPEWIRE_CONF_FILE.write_text(
        _render_pipewire_conf(LADSPA_SO, atten_lim, tone=tone),
        encoding="utf-8",
    )
    print(
        f"==> PipeWire filter config written to: {PIPEWIRE_CONF_FILE} "
        f"(attenuation: {atten_lim} dB, tone: {tone})"
    )

    if _restart_pipewire():
        print(f"Active! Select '{NODE_DESCRIPTION}' as your microphone in OBS (PulseAudio), Discord, Meet or Zoom.")
        print("Tip: If Brave/Chrome or OBS were already open, restart them to reconnect to PipeWire.")
    else:
        print(
            "Config written, but could not restart PipeWire automatically.\n"
            "Run in your terminal:\n"
            "  systemctl --user restart pipewire pipewire-pulse wireplumber"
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
            "  systemctl --user restart pipewire pipewire-pulse wireplumber"
        )
    return 0


def mic_status() -> int:
    """Display installation and live PipeWire status of Trilby Clean Mic."""
    has_so = LADSPA_SO.is_file()
    has_conf = PIPEWIRE_CONF_FILE.is_file()
    tone_info = ""
    if has_conf:
        first_line = PIPEWIRE_CONF_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()[:1]
        if first_line and "--tone " in first_line[0]:
            tone_info = " · " + first_line[0].split("--tone ", 1)[1].split()[0].rstrip("`")

    live_found = False
    if shutil.which("pactl"):
        res = subprocess.run(["pactl", "list", "sources", "short"], capture_output=True, text=True, check=False)
        if res.returncode == 0 and "trilby_clean_mic" in res.stdout:
            live_found = True

    print(f"LADSPA plugin:   {'OK (' + str(LADSPA_SO) + ')' if has_so else 'not installed (run: trilby mic install)'}")
    print(f"PipeWire config: {'enabled (' + str(PIPEWIRE_CONF_FILE) + tone_info + ')' if has_conf else 'disabled'}")
    print(f"Live source:     {'ACTIVE (trilby_clean_mic -> ' + NODE_DESCRIPTION + ')' if live_found else 'inactive'}")
    return 0
