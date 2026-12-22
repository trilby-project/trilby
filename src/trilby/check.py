"""Read-only audiovisual & broadcast system diagnostics for Fedora/RPM."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import os
import platform
import re
import shutil
import subprocess
from typing import Literal

Status = Literal["OK", "WARN", "FAIL", "INFO"]


@dataclass(slots=True)
class CheckResult:
    """Result of a single diagnostic check."""

    category: str
    name: str
    status: Status
    detail: str
    fix: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return asdict(self)


def _run(cmd: list[str], timeout: float = 4.0) -> tuple[int, str, str]:
    """Run a command safely and return (returncode, stdout, stderr)."""
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError:
        return 127, "", "command not found"
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except OSError as exc:
        return 1, "", str(exc)


def _read_os_release() -> dict[str, str]:
    data: dict[str, str] = {}
    try:
        with open("/etc/os-release", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                data[key] = val.strip().strip('"')
    except OSError:
        pass
    return data


def _flatpak_installed(app_id: str) -> bool:
    if not shutil.which("flatpak"):
        return False
    code, _, _ = _run(["flatpak", "info", app_id])
    return code == 0


def check_system() -> list[CheckResult]:
    results: list[CheckResult] = []
    os_info = _read_os_release()
    pretty = os_info.get("PRETTY_NAME", platform.system())
    os_id = os_info.get("ID", "").lower()
    id_like = os_info.get("ID_LIKE", "").lower()
    is_rpm = os_id in {"fedora", "rhel", "rocky", "almalinux", "centos"} or any(
        tok in id_like for tok in ("fedora", "rhel", "centos")
    )

    results.append(
        CheckResult(
            category="Sistema",
            name="Distribución",
            status="OK" if is_rpm else "WARN",
            detail=f"{pretty} (kernel {platform.release()})",
            fix=None
            if is_rpm
            else "Trilby está optimizado para Fedora y derivados del ecosistema RPM.",
        )
    )

    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "desconocido")
    if session == "wayland":
        results.append(
            CheckResult(
                category="Sistema",
                name="Sesión gráfica",
                status="OK",
                detail=f"Wayland ({desktop})",
            )
        )
    elif session == "x11":
        results.append(
            CheckResult(
                category="Sistema",
                name="Sesión gráfica",
                status="WARN",
                detail=f"X11 ({desktop})",
                fix="Se recomienda Wayland + PipeWire para captura moderna y menor tearing.",
            )
        )
    else:
        results.append(
            CheckResult(
                category="Sistema",
                name="Sesión gráfica",
                status="INFO",
                detail=f"Sin sesión gráfica detectada (XDG_SESSION_TYPE='{session or 'vacío'}')",
            )
        )

    return results


def check_audio() -> list[CheckResult]:
    results: list[CheckResult] = []

    pw_active = False
    server_detail = ""
    if shutil.which("pactl"):
        code, out, _ = _run(["pactl", "info"])
        if code == 0:
            for line in out.splitlines():
                if line.lower().startswith("server name:"):
                    server_detail = line.split(":", 1)[1].strip()
                    pw_active = "pipewire" in server_detail.lower()
                    break

    if not pw_active and shutil.which("systemctl"):
        code, out, _ = _run(["systemctl", "--user", "is-active", "pipewire"])
        if code == 0 and out == "active":
            pw_active = True
            server_detail = "pipewire (systemd user)"

    results.append(
        CheckResult(
            category="Audio",
            name="PipeWire",
            status="OK" if pw_active else "FAIL",
            detail=server_detail or "PipeWire no detectado como servidor activo",
            fix=None
            if pw_active
            else "Verificá el servicio con: systemctl --user status pipewire wireplumber",
        )
    )

    rate = None
    quantum = None
    if shutil.which("pw-metadata"):
        code, out, _ = _run(["pw-metadata", "-n", "settings"])
        if code == 0:
            m_rate = re.search(r"clock\.rate'\s+value:'(\d+)'", out)
            m_force_r = re.search(r"clock\.force-rate'\s+value:'(\d+)'", out)
            m_quant = re.search(r"clock\.quantum'\s+value:'(\d+)'", out)
            m_force_q = re.search(r"clock\.force-quantum'\s+value:'(\d+)'", out)
            if m_force_r and int(m_force_r.group(1)) > 0:
                rate = int(m_force_r.group(1))
            elif m_rate:
                rate = int(m_rate.group(1))
            if m_force_q and int(m_force_q.group(1)) > 0:
                quantum = int(m_force_q.group(1))
            elif m_quant:
                quantum = int(m_quant.group(1))

    if rate and quantum:
        latency_ms = (quantum / rate) * 1000.0
        status: Status = "OK" if (rate >= 48000 and latency_ms <= 22.0) else "WARN"
        fix = None
        if rate < 48000:
            fix = "Configurá PipeWire a 48000 Hz (estándar audiovisual/OBS)."
        elif latency_ms > 22.0:
            fix = (
                f"Latencia de buffer alta ({latency_ms:.1f} ms). "
                "Para monitoreo en vivo considerá quantum 256 o 512: "
                "pw-metadata -n settings 0 clock.force-quantum 256"
            )
        results.append(
            CheckResult(
                category="Audio",
                name="Frecuencia y latencia",
                status=status,
                detail=f"{rate} Hz · quantum {quantum} (~{latency_ms:.1f} ms)",
                fix=fix,
            )
        )
    else:
        results.append(
            CheckResult(
                category="Audio",
                name="Frecuencia y latencia",
                status="INFO",
                detail="No se pudo leer clock.rate/clock.quantum desde pw-metadata",
                fix="Instalá pipewire-utils si falta pw-metadata.",
            )
        )

    return results


def check_gpu_and_codecs() -> list[CheckResult]:
    results: list[CheckResult] = []
    gpu_lines: list[str] = []
    has_amd = False
    has_intel = False
    has_nvidia = False

    if shutil.which("lspci"):
        code, out, _ = _run(["lspci"])
        if code == 0:
            for line in out.splitlines():
                if any(
                    tag in line
                    for tag in (
                        "VGA compatible controller",
                        "3D controller",
                        "Display controller",
                    )
                ):
                    desc = line.split(": ", 1)[1] if ": " in line else line
                    gpu_lines.append(desc)
                    low = desc.lower()
                    if re.search(r"\b(?:amd|ati|radeon)\b", low):
                        has_amd = True
                    if re.search(r"\bintel\b", low):
                        has_intel = True
                    if re.search(r"\bnvidia\b", low):
                        has_nvidia = True

    results.append(
        CheckResult(
            category="GPU & Video",
            name="GPU detectada",
            status="OK" if gpu_lines else "WARN",
            detail="; ".join(gpu_lines) if gpu_lines else "No se detectaron GPUs vía lspci",
        )
    )

    # Track verified hardware encoding capabilities on this actual machine
    verified_vaapi_encoders: set[str] = set()
    nvidia_hw_ready = False
    vaapi_encoder_nodes: list[str] = []

    # VA-API check per DRM render node (handles multi-GPU cleanly)
    if has_amd or has_intel:
        render_nodes = sorted(
            f"/dev/dri/{entry}"
            for entry in (os.listdir("/dev/dri") if os.path.isdir("/dev/dri") else [])
            if entry.startswith("renderD")
        )
        if shutil.which("vainfo") and render_nodes:
            for node in render_nodes:
                code, out, err = _run(["vainfo", "--display", "drm", "--device", node])
                combined = f"{out}\n{err}"
                driver_m = re.search(r"Driver version:\s*(.+)", combined)
                driver_name = driver_m.group(1).strip() if driver_m else "driver desconocido"
                enc_profiles: list[str] = []
                for label, ff_enc, pattern in (
                    ("H.264", "h264_vaapi", r"VAProfileH264\w+\s*:\s*VAEntrypointEncSlice"),
                    ("HEVC", "hevc_vaapi", r"VAProfileHEVC\w+\s*:\s*VAEntrypointEncSlice"),
                    ("AV1", "av1_vaapi", r"VAProfileAV1\w+\s*:\s*VAEntrypointEncSlice"),
                ):
                    if re.search(pattern, combined):
                        enc_profiles.append(label)
                        if code == 0:
                            verified_vaapi_encoders.add(ff_enc)

                if code == 0 and enc_profiles:
                    vaapi_encoder_nodes.append(node)
                    results.append(
                        CheckResult(
                            category="GPU & Video",
                            name=f"VA-API ({node})",
                            status="OK",
                            detail=f"Encoding HW [{', '.join(enc_profiles)}] · {driver_name}",
                        )
                    )
                elif code == 0:
                    low_drv = driver_name.lower()
                    is_navi24 = any(t in low_drv for t in ("navi24", "rx 6400", "rx 6500"))
                    note = (
                        "Solo decodificación (Navi 24 no tiene encoder HW en silicio)"
                        if is_navi24
                        else "Sin perfiles de encoding H.264/HEVC/AV1"
                    )
                    results.append(
                        CheckResult(
                            category="GPU & Video",
                            name=f"VA-API ({node})",
                            status="INFO" if is_navi24 else "WARN",
                            detail=f"{note} · {driver_name}",
                            fix=None
                            if is_navi24
                            else "Verificá drivers VA-API (intel-media-driver o mesa-va-drivers-freeworld).",
                        )
                    )

            if vaapi_encoder_nodes and len(render_nodes) > 1:
                results.append(
                    CheckResult(
                        category="GPU & Video",
                        name="Multi-GPU OBS/FFmpeg",
                        status="INFO",
                        detail=(
                            f"Sistema multi-GPU: usá {', '.join(vaapi_encoder_nodes)} "
                            "como dispositivo VA-API en OBS/FFmpeg"
                        ),
                    )
                )
        elif not shutil.which("vainfo"):
            results.append(
                CheckResult(
                    category="GPU & Video",
                    name="Aceleración VA-API (Encoding)",
                    status="WARN",
                    detail="vainfo no está instalado (no se pudo verificar hardware encoding)",
                    fix="Instalá libva-utils: sudo dnf install libva-utils",
                )
            )

    # NVIDIA NVENC check
    if has_nvidia:
        if shutil.which("nvidia-smi"):
            code, out, _ = _run(
                ["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"]
            )
            nvidia_hw_ready = code == 0
            results.append(
                CheckResult(
                    category="GPU & Video",
                    name="Driver NVIDIA / NVENC",
                    status="OK" if nvidia_hw_ready else "WARN",
                    detail=out if nvidia_hw_ready else "nvidia-smi devolvió error",
                    fix=None if nvidia_hw_ready else "Verificá akmod-nvidia en RPM Fusion.",
                )
            )
        else:
            results.append(
                CheckResult(
                    category="GPU & Video",
                    name="Driver NVIDIA / NVENC",
                    status="WARN",
                    detail="GPU NVIDIA detectada pero nvidia-smi no está disponible (posible Nouveau)",
                    fix="Para NVENC en OBS/FFmpeg instalá el driver propietario desde RPM Fusion.",
                )
            )

    # FFmpeg encoders check — cross-referenced against actual GPU capabilities
    if shutil.which("ffmpeg"):
        code, out, _ = _run(["ffmpeg", "-hide_banner", "-encoders"])
        if code == 0:
            usable_hw: list[str] = []
            for enc in ("h264_vaapi", "hevc_vaapi", "av1_vaapi"):
                if enc in verified_vaapi_encoders and re.search(rf"\b{enc}\b", out):
                    usable_hw.append(enc)
            if nvidia_hw_ready:
                for enc in ("h264_nvenc", "hevc_nvenc", "av1_nvenc"):
                    if re.search(rf"\b{enc}\b", out):
                        usable_hw.append(enc)

            audio_encs = [
                enc
                for enc in ("libopus", "aac", "libfdk_aac")
                if re.search(rf"\b{enc}\b", out)
            ]
            has_x264 = bool(re.search(r"\blibx264\b", out))
            status_ff: Status = (
                "OK" if (usable_hw and has_x264 and "libopus" in audio_encs) else "WARN"
            )
            detail_ff = (
                f"HW utilizable en tu GPU: {', '.join(usable_hw) or 'ninguno verificado'} | "
                f"CPU libx264: {'sí' if has_x264 else 'no'} | "
                f"Audio: {', '.join(audio_encs) or 'básico'}"
            )
            fix_ff = None
            if not has_x264:
                fix_ff = (
                    "FFmpeg de Fedora (ffmpeg-free) no incluye libx264 completo. "
                    "Con RPM Fusion: sudo dnf swap ffmpeg-free ffmpeg --allowerasing"
                )
            elif not usable_hw:
                fix_ff = (
                    "FFmpeg está instalado pero ninguna GPU reportó encoding por hardware utilizable."
                )
            results.append(
                CheckResult(
                    category="GPU & Video",
                    name="FFmpeg Encoders",
                    status=status_ff,
                    detail=detail_ff,
                    fix=fix_ff,
                )
            )
    else:
        results.append(
            CheckResult(
                category="GPU & Video",
                name="FFmpeg Encoders",
                status="FAIL",
                detail="ffmpeg no está instalado",
                fix="Instalá ffmpeg: sudo dnf install ffmpeg",
            )
        )

    return results


def check_cameras() -> list[CheckResult]:
    results: list[CheckResult] = []
    if not shutil.which("v4l2-ctl"):
        results.append(
            CheckResult(
                category="Captura",
                name="Cámaras V4L2",
                status="INFO",
                detail="v4l2-ctl no está instalado (no se inspeccionaron cámaras)",
                fix="Para auditar formatos YUYV/MJPEG instalá: sudo dnf install v4l-utils",
            )
        )
        return results

    code, out, _ = _run(["v4l2-ctl", "--list-devices"])
    if code != 0 or not out:
        results.append(
            CheckResult(
                category="Captura",
                name="Cámaras V4L2",
                status="INFO",
                detail="Sin cámaras/capturadoras V4L2 conectadas actualmente",
            )
        )
        return results

    devices: list[tuple[str, str]] = []
    current_name = ""
    for line in out.splitlines():
        if not line.startswith("\t") and line.strip().endswith(":"):
            current_name = line.strip().rstrip(":")
        elif line.strip().startswith("/dev/video") and current_name:
            devices.append((current_name, line.strip()))
            current_name = ""

    if not devices:
        results.append(
            CheckResult(
                category="Captura",
                name="Cámaras V4L2",
                status="INFO",
                detail="Sin dispositivos /dev/video activos",
            )
        )
        return results

    for name, dev in devices:
        c2, out2, _ = _run(["v4l2-ctl", "-d", dev, "--list-formats"])
        formats = re.findall(r"'([A-Z0-9]{4})'", out2) if c2 == 0 else []
        fmt_str = ", ".join(dict.fromkeys(formats)) or "sin formatos legibles"
        results.append(
            CheckResult(
                category="Captura",
                name=f"V4L2 ({dev})",
                status="OK",
                detail=f"{name} · formatos: {fmt_str}",
            )
        )

    return results


def check_tools() -> list[CheckResult]:
    results: list[CheckResult] = []

    app_checks = [
        ("OBS Studio", "obs", "com.obsproject.Studio", "sudo dnf install obs-studio"),
        ("Kdenlive", "kdenlive", "org.kde.kdenlive", "sudo dnf install kdenlive"),
        ("Podman", "podman", None, "sudo dnf install podman"),
        ("Tailscale", "tailscale", None, "https://tailscale.com/download/linux"),
    ]

    for label, binary, flatpak_id, install_hint in app_checks:
        path = shutil.which(binary)
        has_fp = bool(flatpak_id and _flatpak_installed(flatpak_id))

        if path and has_fp:
            code, ver, _ = _run([binary, "--version"])
            first_line = ver.splitlines()[0] if code == 0 and ver else path
            results.append(
                CheckResult(
                    category="Herramientas",
                    name=label,
                    status="WARN",
                    detail=(
                        f"Instalación duplicada: sistema ({first_line}) + "
                        f"Flatpak ({flatpak_id})"
                    ),
                    fix=(
                        "Tener ambos instalados puede mezclar perfiles, plugins y permisos PipeWire/VA-API. "
                        f"Conviene dejar uno solo (ej: flatpak uninstall {flatpak_id} o quitar el paquete RPM)."
                    ),
                )
            )
        elif path:
            code, ver, _ = _run([binary, "--version"])
            first_line = ver.splitlines()[0] if code == 0 and ver else path
            results.append(
                CheckResult(
                    category="Herramientas",
                    name=label,
                    status="OK",
                    detail=first_line,
                )
            )
        elif has_fp:
            results.append(
                CheckResult(
                    category="Herramientas",
                    name=label,
                    status="OK",
                    detail=f"Instalado vía Flatpak ({flatpak_id})",
                )
            )
        else:
            results.append(
                CheckResult(
                    category="Herramientas",
                    name=label,
                    status="WARN",
                    detail="No instalado",
                    fix=f"Instalar: {install_hint}",
                )
            )

    if shutil.which("systemctl"):
        code, out, _ = _run(["systemctl", "is-active", "cockpit.socket"])
        if code == 0 and out == "active":
            results.append(
                CheckResult(
                    category="Herramientas",
                    name="Cockpit",
                    status="OK",
                    detail="cockpit.socket activo (puerto 9090)",
                )
            )
        else:
            results.append(
                CheckResult(
                    category="Herramientas",
                    name="Cockpit",
                    status="INFO",
                    detail="cockpit.socket inactivo o no instalado",
                    fix="Opcional para gestión web: sudo systemctl enable --now cockpit.socket",
                )
            )

    return results


def check_broadcast_hub() -> list[CheckResult]:
    """Check broadcast ingest / streaming servers (native binaries or Podman/Docker containers)."""
    results: list[CheckResult] = []

    containers: list[tuple[str, str, str]] = []
    for runtime in ("podman", "docker"):
        if not shutil.which(runtime):
            continue
        code, out, _ = _run(
            [runtime, "ps", "-a", "--format", "{{.Names}}\t{{.Image}}\t{{.Status}}"]
        )
        if code == 0 and out:
            for line in out.splitlines():
                parts = line.split("\t")
                if len(parts) == 3:
                    containers.append((parts[0], parts[1], f"{runtime}: {parts[2]}"))

    servers = [
        ("MediaMTX", "mediamtx", ("mediamtx",)),
        ("Datarhei Restreamer", "restreamer", ("restreamer", "datarhei")),
        ("SRS (Simple Realtime Server)", "srs", ("ossrs/srs", "/srs:")),
    ]

    found_any = False
    for label, binary, img_tokens in servers:
        bin_path = shutil.which(binary)
        matched_ct = [
            f"{name} ({status})"
            for name, image, status in containers
            if any(tok in image.lower() or tok in name.lower() for tok in img_tokens)
        ]

        if bin_path or matched_ct:
            found_any = True
            details: list[str] = []
            if bin_path:
                details.append(f"binario: {bin_path}")
            if matched_ct:
                details.append(f"contenedor: {', '.join(matched_ct)}")
            results.append(
                CheckResult(
                    category="Broadcast & Ingesta (Hub)",
                    name=label,
                    status="OK",
                    detail=" · ".join(details),
                )
            )

    if not found_any:
        results.append(
            CheckResult(
                category="Broadcast & Ingesta (Hub)",
                name="Servidores SRT/WebRTC (MediaMTX / Restreamer / SRS)",
                status="INFO",
                detail="Ningún servidor de ingesta detectado (ni nativo ni en contenedores Podman/Docker)",
                fix="Ejemplo rápido con Podman: podman run -d --name mediamtx --network=host docker.io/bluenviron/mediamtx:latest",
            )
        )

    return results


def check_automation_and_mcp() -> list[CheckResult]:
    """Check multimedia editors, XML/MLT engines, and MCP/AI runtime readiness."""
    results: list[CheckResult] = []

    melt_bin = shutil.which("melt") or shutil.which("melt-7")
    if melt_bin:
        code, ver, _ = _run([melt_bin, "--version"])
        detail = ver.splitlines()[0] if code == 0 and ver else melt_bin
        results.append(
            CheckResult(
                category="Automatización & MCP",
                name="MLT Engine (melt)",
                status="OK",
                detail=f"{detail} (render headless de proyectos XML/Kdenlive)",
            )
        )
    else:
        results.append(
            CheckResult(
                category="Automatización & MCP",
                name="MLT Engine (melt)",
                status="INFO",
                detail="No instalado (opcional para renderizar proyectos .kdenlive/MLT XML por CLI)",
                fix="Instalar: sudo dnf install mlt",
            )
        )

    extra_editors = [
        ("Drift", "drift", "org.cutwire.Drift"),
        ("Natron", "Natron", "fr.natron.Natron"),
        ("HandBrake", "ghb", "fr.handbrake.ghb"),
        ("Shotcut", "shotcut", "org.shotcut.Shotcut"),
        ("Blender", "blender", "org.blender.Blender"),
    ]
    detected_editors: list[str] = []
    duplicate_editors: list[str] = []
    for label, binary, flatpak_id in extra_editors:
        has_bin = bool(shutil.which(binary))
        has_fp = bool(flatpak_id and _flatpak_installed(flatpak_id))
        if has_bin and has_fp:
            detected_editors.append(f"{label} (RPM + Flatpak)")
            duplicate_editors.append(label)
        elif has_bin:
            detected_editors.append(label)
        elif has_fp:
            detected_editors.append(f"{label} (Flatpak)")

    results.append(
        CheckResult(
            category="Automatización & MCP",
            name="Suite audiovisual adicional",
            status="WARN" if duplicate_editors else ("OK" if detected_editors else "INFO"),
            detail=", ".join(detected_editors)
            if detected_editors
            else "Ninguno adicional detectado en PATH/Flatpak (Kdenlive activo como editor principal)",
            fix=(
                f"Instalación duplicada (sistema + Flatpak) en: {', '.join(duplicate_editors)}."
                if duplicate_editors
                else None
            ),
        )
    )

    if shutil.which("node") and shutil.which("npx"):
        code, ver, _ = _run(["node", "--version"])
        results.append(
            CheckResult(
                category="Automatización & MCP",
                name="Node.js / npx (Remotion & MCP)",
                status="OK",
                detail=f"Node {ver}" if code == 0 and ver else "node y npx disponibles",
            )
        )
    else:
        results.append(
            CheckResult(
                category="Automatización & MCP",
                name="Node.js / npx (Remotion & MCP)",
                status="INFO",
                detail="No instalado (necesario para Remotion o servidores MCP en Node.js)",
                fix="Instalar: sudo dnf install nodejs",
            )
        )

    uv_bin = shutil.which("uv")
    has_mcp_py = False
    try:
        __import__("mcp")
        has_mcp_py = True
    except ImportError:
        pass

    if has_mcp_py or uv_bin:
        parts = []
        if has_mcp_py:
            parts.append("Python SDK 'mcp' instalado")
        if uv_bin:
            parts.append("uv disponible")
        results.append(
            CheckResult(
                category="Automatización & MCP",
                name="Runtime MCP (Python)",
                status="OK",
                detail=" · ".join(parts),
            )
        )
    else:
        results.append(
            CheckResult(
                category="Automatización & MCP",
                name="Runtime MCP (Python)",
                status="OK",
                detail="`trilby mcp` integrado (stdlib, 0 deps) · `uv` opcional no instalado",
                fix="Para `trilby transcribe` instalá uv: sudo dnf install uv",
            )
        )

    return results


def run_check() -> list[CheckResult]:
    """Execute all read-only diagnostic checks."""
    results: list[CheckResult] = []
    results.extend(check_system())
    results.extend(check_audio())
    results.extend(check_gpu_and_codecs())
    results.extend(check_cameras())
    results.extend(check_tools())
    results.extend(check_broadcast_hub())
    results.extend(check_automation_and_mcp())
    return results
