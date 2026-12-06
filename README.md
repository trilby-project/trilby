# Trilby

**Ingeniería abierta para la producción audiovisual sobre Fedora y el ecosistema RPM.**

Manifiesto oficial: [docs/MANIFESTO.md](docs/MANIFESTO.md).

## Comandos disponibles (`v0.2.0`)

### 1. `trilby check`
Audita tu sistema Linux (solo lectura, sin modificar nada) para producción audiovisual, grabación y streaming:

- **Sistema y sesión:** distribución Fedora/RPM, kernel y sesión gráfica (`Wayland` / `X11`).
- **Audio (PipeWire):** estado de PipeWire, frecuencia de muestreo (48 kHz) y tamaño de buffer (*quantum* / latencia).
- **GPU y codificación por hardware:** inspección por nodo DRM (`/dev/dri/renderD*` para sistemas multi-GPU), perfiles `VA-API`, `NVENC` y encoders reales en `ffmpeg` cruzados con tu GPU.
- **Captura de video (V4L2):** cámaras y formatos soportados (`YUYV`, `MJPEG`).
- **Herramientas y duplicados:** `OBS Studio`, `Kdenlive`, `Podman`, `Tailscale`, `Cockpit`, alertando si existen instalaciones duplicadas RPM + Flatpak.
- **Broadcast & Ingesta (Hub):** detección de `MediaMTX`, `Datarhei Restreamer` y `SRS` (nativos o en contenedores Podman/Docker).
- **Automatización & MCP:** `melt` (MLT XML), `Drift`, `Natron`, `HandBrake`, `Node.js/npx` y runtime MCP (`uv` / Python `mcp`).

```bash
trilby check
trilby check --json
```

### 2. `trilby transcribe`
Transcripción local con marcas de tiempo exactas por palabra mediante `faster-whisper` (`word_timestamps=True`, `vad_filter=True`), con salida en `.srt` y `.json`.

Preparar el entorno aislado (una sola vez, requiere `uv`):

```bash
trilby transcribe --install-env
```

Transcribir un audio o video (generando `.srt` estático, `.json` por palabra y/o `.ass` animado):

```bash
trilby transcribe entrevista.mp4 --lang es --model small \
  --srt entrevista.srt \
  --json entrevista.json \
  --ass entrevista.ass --ass-style highlight --max-words 4
```

También podés regenerar subtítulos `.ass` (`highlight` o `build`) instantáneamente a partir de un `.json` ya generado sin volver a correr Whisper:

```bash
trilby transcribe entrevista.json --ass entrevista_build.ass --ass-style build --max-words 4
```

## Licencia

Apache License 2.0.
