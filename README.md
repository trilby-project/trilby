# Trilby

**Ingeniería abierta para la producción audiovisual sobre Fedora y el ecosistema RPM.**

## `trilby doctor` (v0.1.0)

`trilby doctor` audita tu sistema Linux (en modo solo lectura, sin modificar nada) para verificar si está correctamente configurado para producción audiovisual, grabación y streaming de baja latencia:

- **Sistema y sesión:** distribución Fedora/RPM, versión de kernel y sesión gráfica (`Wayland` / `X11`).
- **Audio (PipeWire):** estado de PipeWire, frecuencia de muestreo (48 kHz) y tamaño de buffer (*quantum* / latencia).
- **GPU y codificación por hardware:** detección de GPU, perfiles `VA-API` (`vainfo`), `NVENC`, presencia de `mesa-va-drivers-freeworld` en Fedora y encoders reales en `ffmpeg` (`h264_vaapi`, `hevc_vaapi`, `av1_vaapi`, `h264_nvenc`, `libopus`, `aac`).
- **Captura de video (V4L2):** detección de cámaras y formatos soportados (`YUYV`, `MJPEG`).
- **Stack de producción y red:** `obs`, `kdenlive`, `ffmpeg`, `podman`, `tailscale` y `cockpit`.

### Uso rápido

Sin instalar dependencias externas (Python 3 estándar):

```bash
PYTHONPATH=src python3 -m trilby doctor
```

Salida estructurada en JSON (para automatización o agentes):

```bash
PYTHONPATH=src python3 -m trilby doctor --json
```

Instalación editable local:

```bash
pip install --no-build-isolation --no-deps -e .
trilby doctor
```

## Licencia

Apache License 2.0.
