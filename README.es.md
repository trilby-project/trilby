> [English](README.md) | **Español**

# Trilby

[![CI](https://github.com/trilby-project/trilby/actions/workflows/ci.yml/badge.svg)](https://github.com/trilby-project/trilby/actions/workflows/ci.yml)

**Ingeniería abierta para la producción audiovisual sobre Fedora y el ecosistema RPM.**

Manifiesto oficial: [docs/MANIFESTO.es.md](docs/MANIFESTO.es.md) · **Manual Técnico:** [TRILBY_MANUAL.es.md](docs/manual/TRILBY_MANUAL.es.md) · Guías rápidas: [Vivo, Multistream y Cámaras IP](docs/guides/live-studio-hub.es.md) · [Micrófono, Audio y Shorts](docs/guides/vertical-clips-and-audio.es.md) · Guía para agentes IA: [AGENTS.md](AGENTS.md)

---

## Instalación rápida (Fedora / Linux)

**Requisitos base:** Python 3.10+ (sin dependencias externas de Python en el núcleo). `trilby hub` ejecuta **MediaMTX** mediante `podman` *rootless* o binario nativo; `trilby transcribe` requiere `uv` y `ffmpeg`; `trilby audio`, `trilby clip`, relays RTMP y captura USB requieren `ffmpeg`.

### Opción 1 — Paquete RPM nativo en Fedora y Rocky/Alma/RHEL 10 vía COPR (recomendada en sistemas RPM)
```bash
sudo dnf copr enable trilby-project/trilby
sudo dnf install trilby
trilby check
```

*(Los motores opcionales de IA/audio como `faster-whisper` y `DeepFilterNet` se descargan bajo demanda en tu carpeta personal mediante `trilby transcribe --install-env` y `trilby audio --install-env`.)*

### Opción 2 — Instalación en una línea con `uv` (cualquier distro Linux)
```bash
uv tool install git+https://github.com/trilby-project/trilby.git
trilby check
```

### Opción 3 — Clonando el repositorio
```bash
git clone https://github.com/trilby-project/trilby.git
cd trilby
pip install --user --no-build-isolation --no-deps -e .
trilby check
```

*(También podés probarlo sin instalar nada: `PYTHONPATH=src python3 -m trilby check`).*

---

## Comandos disponibles (`v0.9.7`)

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
Transcripción local con marcas de tiempo exactas por palabra mediante `faster-whisper` (`word_timestamps=True`, `vad_filter=True`), en entorno aislado con `uv`.

Preparar el entorno aislado (una sola vez):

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

Regenerar `.ass` al instante a partir de un `.json` ya existente sin volver a correr Whisper:

```bash
trilby transcribe "/home/user/Vídeos/video.json" --max-words 4
```

Para subtítulos estáticos `.srt` o rutas personalizadas, indicá el flag explícito (`--srt`, `--json` o `--ass`).

### 3. `trilby audio`
Limpieza local de ruido de voz mediante **DeepFilterNet** (binario nativo en Rust, licencia MIT/Apache-2.0, ~35 MB, sin PyTorch) + perfiles de tono en FFmpeg (`-16 LUFS`):

- **`raw`**: solo DeepFilterNet (limpio, sin EQ ni compresión).
- **`natural`** *(por defecto)*: `highpass 70 Hz` + compresión suave + `loudnorm -16 LUFS` (voz limpia y fiel).
- **`warm`**: cuerpo equilibrado (`+3.5 dB` en 120 Hz, `+1.5 dB` en 220 Hz, `-1.5 dB` en 4.5 kHz) + compresión + `-16 LUFS`.
- **`radio`**: cuerpo fuerte de locución (`+7 dB` en 120 Hz, `+2.5 dB` en 220 Hz, `-3 dB` en 4.5 kHz) + compresión + `-16 LUFS`.
- **`compare`**: genera los 4 perfiles sobre el mismo tramo para elegir con el oído.

Instalar DeepFilterNet (una sola vez, ~35 MB):

```bash
trilby audio --install-env
```

Uso:

```bash
# Limpieza con perfil natural por defecto (genera video_natural.mp3)
trilby audio "/home/user/Vídeos/video.mp4"

# Devolver MP4 listo sin recodificar el video (genera video_natural.mp4)
trilby audio "/home/user/Vídeos/video.mp4" --keep-video

# Comparar los 4 perfiles en 15 segundos
trilby audio "/home/user/Vídeos/video.mp4" --tone compare -s 0 -t 15
```

### 4. `trilby extract`
Extrae la pista de audio limpia a 48 kHz desde cualquier video (`wav`, `mp3`, `opus` o `flac`):

```bash
# Por defecto: WAV 48 kHz sin pérdida en la misma carpeta del video
trilby extract "/home/user/Vídeos/video.mp4"

# Extraer Opus o MP3 en mono de un tramo específico
trilby extract "/home/user/Vídeos/video.mp4" --format opus --mono -s 10 -t 30
```

### 5. `trilby mic`
Micrófono virtual limpio en tiempo real sobre **PipeWire** (**`Trilby Clean Mic`**) usando el plugin LADSPA de **DeepFilterNet** (`libdeep_filter_ladspa.so`, licencia MIT/Apache-2.0). Elimina ruidos de teclado, ventiladores y zumbidos **en vivo** en OBS Studio, Discord, Zoom y navegadores.

```bash
# Activar el micrófono virtual limpio (descarga el plugin LADSPA automáticamente la primera vez)
trilby mic on

# Activar con ecualización nativa en PipeWire ('warm' o 'radio' inspirada en Shure SM7B)
trilby mic on --tone radio

# Verificar estado en PipeWire
trilby mic status

# Desactivar y limpiar la configuración de PipeWire
trilby mic off
```

### 6. `trilby mcp`
Servidor **Model Context Protocol (MCP)** sin dependencias externas sobre `stdio` (JSON-RPC 2.0) que expone las 13 herramientas de Trilby (`trilby_check`, `trilby_transcribe`, `trilby_audio`, `trilby_extract`, `trilby_mic_status`, `trilby_hub_status`, `trilby_hub_record`, `trilby_hub_add_camera`, `trilby_hub_remove_camera`, `trilby_hub_relay`, `trilby_hub_markers`, `trilby_hub_usb`, `trilby_clip`) de forma nativa a cualquier cliente IA compatible (Antigravity, Claude Desktop/Code, Codex, OpenCode, Cursor).

Configuración en tu cliente MCP (ej. `~/.gemini/config/mcp_config.json` o `claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "trilby": {
      "command": "trilby",
      "args": ["mcp"]
    }
  }
}
```

### 7. `trilby hub`
Controlador portable de ingesta broadcast, gestor de cámaras IP, mosaico **Multiview** en vivo y pestaña nativa para **Cockpit** sobre **MediaMTX** (MIT). Despliega MediaMTX mediante **Podman** *rootless* (Linux) o binario nativo, gestiona grabación nativa **`fMP4`** resistente a cortes con retención de disco configurable vía API REST local (`127.0.0.1:9997`) y levanta un panel web de estudio y Multiview sin dependencias externas (`http://127.0.0.1:8765`).

```bash
# Generar mediamtx.yml y levantar MediaMTX (Podman rootless o binario nativo)
trilby hub up

# Agregar una cámara IP (RTSP/SRT/RTMP) con retención de 7 días (carga en caliente)
trilby hub add cam_patio "rtsp://user:pass@192.168.0.50:554/stream1" --retention 7d --record

# Listar o quitar cámaras IP configuradas
trilby hub cameras
trilby hub remove cam_patio

# Mostrar URLs listas para copiar (SRT, RTSP para OBS, RTMP y WebRTC en LAN + Tailscale)
trilby hub urls cam1

# Ver streams activos y estado de grabación
trilby hub status

# Activar/desactivar grabación nativa fMP4 y elegir tamaño de bloque (5m, 10m, 15m, 30m, 1h, 24h)
trilby hub record cam1 on
trilby hub segment 30m

# Guardar marcadores en vivo (con unión automática entre bloques fMP4) y renderizar/transcribir clips
trilby hub mark cam1 "Momento clave" --pre-roll 15 --duration 30
trilby hub markers
trilby hub clip <marker_id> --layout crop --subs --clean-audio
trilby hub transcribe <marker_id>

# Ingesta directa de webcam USB / capturadora HDMI-a-USB (V4L2 + VA-API/NVENC/CPU + audio PipeWire)
trilby hub add-usb cam_usb /dev/video0 --size 1920x1080 --fps 30 --audio default --start
trilby hub usb list

# Multistream a YouTube, Twitch, Cloudflare Stream o Kick (supervisor con reconexión automática)
trilby hub relay add youtube cam1 "rtmp://a.rtmp.youtube.com/live2/TU_CLAVE"
trilby hub relay start youtube
trilby hub relay list
trilby hub relay stop youtube

# Abrir el panel web de estudio y Multiview (http://127.0.0.1:8765)
trilby hub ui

# Pestaña nativa en Cockpit (https://localhost:9090/trilby-hub)
# Se instala automáticamente con el paquete RPM/COPR; solo hace falta en instalaciones desde código fuente:
trilby hub cockpit install
trilby hub cockpit status

# Apagar MediaMTX limpiamente
trilby hub stop
```

### 8. `trilby clip`
Recorta un tramo y exporta un MP4 vertical **1080x1920 (`9:16`)** listo para YouTube Shorts, Instagram Reels y TikTok en una sola pasada de codificación de video:

- **`--layout crop`** *(por defecto)*: recorta el centro del `16:9` para llenar `1080x1920` con escalado Lanczos + realce adaptativo de contornos (`--sharpen 0.35` por defecto).
- **`--layout blur`**: mantiene el cuadro `16:9` entero en el centro sobre un fondo difuminado (ideal para pantallas, gráficos o tutoriales).
- **`--subs`**: transcribe el recorte y quema subtítulos `.ass` animados en zona segura vertical (3 palabras por bloque).
- **`--clean-audio`**: limpia el audio del recorte con DeepFilterNet antes de renderizar (ajustable con `--audio-tone` y `--atten <dB>`).

```bash
# Clip vertical de 35s arrancando en el segundo 120 (recorte centrado)
trilby clip "/home/user/Vídeos/video.mp4" -s 120 -t 35

# Clip vertical con fondo difuminado, audio limpio y subtítulos animados verticales
trilby clip "/home/user/Vídeos/video.mp4" -s 120 -t 35 --layout blur --clean-audio --subs
```

---

## Apoyar el proyecto

Si Trilby te ahorra tiempo en tu flujo audiovisual o de broadcast y querés apoyar su desarrollo continuo:

- **Cafecito (Argentina / Mercado Pago):** https://cafecito.app/trilby
- **USDT (BNB Smart Chain BEP20 / Polygon):** `0x8D833b77c0D27bCcA8786138b8574fB9769D0Fc1`
- **USDT (Tron TRC20):** `TBU8h5vTA7MB2QrX79Q3ccXMjQuMdR3K7o`

---

## Licencia

Apache License 2.0 — ver [LICENSE](LICENSE).
