# Trilby

**Ingeniería abierta para la producción audiovisual sobre Fedora y el ecosistema RPM.**

Manifiesto oficial: [docs/MANIFESTO.md](docs/MANIFESTO.md).

## Instalación rápida (Fedora / Linux)

**Requisitos base:** Python 3.10+ (sin dependencias externas para `trilby check`). Para `trilby transcribe` se requiere `uv` y `ffmpeg`.

### Opción 1 — Instalación en una línea con `uv` (recomendada)
```bash
uv tool install git+https://github.com/trilby-project/trilby.git
trilby check
```

### Opción 2 — Clonando el repositorio
```bash
git clone https://github.com/trilby-project/trilby.git
cd trilby
pip install --user --no-build-isolation --no-deps -e .
trilby check
```

*(También podés probarlo sin instalar nada: `PYTHONPATH=src python3 -m trilby check`).*

## Comandos disponibles (`v0.3.0`)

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

Transcribir un audio o video (genera automáticamente `.json` y `.ass` en la misma carpeta del video):

```bash
trilby transcribe "/home/user/Vídeos/video.mp4"
```

Transcribir y **devolver directamente un nuevo MP4 con los subtítulos `.ass` quemados** en un solo comando (`video_subs.mp4`):

```bash
trilby transcribe "/home/user/Vídeos/video.mp4" --burn
```

Si pasás un `.json` ya existente, regenera `.ass` al instante sin volver a correr Whisper:

```bash
trilby transcribe "/home/user/Vídeos/video.json" --max-words 4
```

Para generar subtítulos estáticos `.srt` o rutas personalizadas, indicá el flag explícito (`--srt`, `--json` o `--ass`).

### 3. `trilby audio`
Limpieza y restauración local de voz con cadena cálida de estudio en FFmpeg (`-16 LUFS`) y tres modos:
- **`fast`** (*DeepFilterNet*, MIT/Apache-2.0): eliminación rápida de ruido de fondo en CPU.
- **`studio`** (*resemble-enhance*, MIT): restauración neuronal + eliminación de eco/reverberación de sala.
- **`compare`**: procesa el mismo tramo con original + `fast` + `studio` para comparación A/B directa.

Instalar motores aislados (una sola vez):

```bash
trilby audio --install-env fast
trilby audio --install-env studio
```

Uso:

```bash
# Limpieza rápida de ruido (genera video_fast.mp3 en la misma carpeta)
trilby audio "/home/user/Vídeos/video.mp4" --mode fast

# Restauración de estudio y reempaquetado de video (genera video_studio.mp4)
trilby audio "/home/user/Vídeos/video.mp4" --mode studio --keep-video

# Comparación A/B en los primeros 15 segundos (genera _original.mp3, _fast.mp3 y _studio.mp3)
trilby audio "/home/user/Vídeos/video.mp4" --mode compare -s 0 -t 15
```

## Licencia

Apache License 2.0.
