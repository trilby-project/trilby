> [English](TRILBY_MANUAL.md) | **Español**

# Manual Técnico de Referencia de Trilby (`v0.9.6`)

**Ingeniería audiovisual abierta, ingesta broadcast y automatización con IA/MCP para Fedora y el ecosistema RPM.**

*(¿Buscás guías rápidas paso a paso? Seguí usando las guías cortas: [Vivo, Multistream y Cámaras IP](../guides/live-studio-hub.es.md) y [Micrófono, Audio y Shorts](../guides/vertical-clips-and-audio.es.md).)*

---

## Índice

1. [Arquitectura del Sistema](#1-arquitectura-del-sistema)
2. [Instalación y Estructura de Directorios](#2-instalación-y-estructura-de-directorios)
3. [Referencia Completa de Comandos y Funcionamiento Interno](#3-referencia-completa-de-comandos-y-funcionamiento-interno)
   - [3.1 `trilby check`](#31-trilby-check)
   - [3.2 `trilby transcribe`](#32-trilby-transcribe)
   - [3.3 `trilby audio`](#33-trilby-audio)
   - [3.4 `trilby extract`](#34-trilby-extract)
   - [3.5 `trilby mic`](#35-trilby-mic)
   - [3.6 `trilby hub`](#36-trilby-hub)
   - [3.7 `trilby clip`](#37-trilby-clip)
   - [3.8 `trilby mcp`](#38-trilby-mcp)
4. [Red, Puertos y Producción Remota](#4-red-puertos-y-producción-remota)
5. [Guía de Resolución de Problemas (Troubleshooting)](#5-guía-de-resolución-de-problemas-troubleshooting)

---

## 1. Arquitectura del Sistema

Trilby se organiza en tres capas desacopladas construidas sobre componentes open-source con licencias permisivas (Apache 2.0 / MIT / BSD) y **cero dependencias externas de Python** en el núcleo de la CLI:

```text
┌────────────────────────────────────────────────────────────────────────────┐
│  CAPA 1 · Trilby Hub (Ingesta, Enrutamiento, Grabación, Marcas y Relays)   │
│  OBS / Móviles (SRT/RTMP/WHIP) + Cámaras IP (RTSP) + USB/HDMI (V4L2)       │
│        └──► MediaMTX (Podman rootless o binario nativo)                    │
│               ├──► Bloques fMP4 a prueba de cortes + Marcadores en vivo    │
│               ├──► Previews baja latencia (WebRTC ~0.2 s / LL-HLS ~2 s)    │
│               ├──► Relays RTMP con reconexión automática (-c:v copy + AAC) │
│               └──► Control: API local :9997 ◄── Panel :8765 / Cockpit      │
├────────────────────────────────────────────────────────────────────────────┤
│  CAPA 2 · Trilby Studio (Estación de Trabajo Fedora / RPM)                 │
│  trilby check (DRM/VA-API, PipeWire, V4L2, duplicados RPM/Flatpak)         │
│  trilby mic   (PipeWire filter-chain + DeepFilterNet LADSPA + EQ biquad)   │
│  trilby audio / trilby extract (DeepFilterNet Rust + FFmpeg -16 LUFS)      │
├────────────────────────────────────────────────────────────────────────────┤
│  CAPA 3 · Trilby Factory (Posproducción con IA y Automatización Agéntica)  │
│  trilby transcribe (faster-whisper en uv aislado -> .json / .ass / .srt)   │
│  trilby clip       (1080x1920 en una pasada crop/blur + CAS + .ass vert.)  │
│  trilby mcp        (Servidor MCP JSON-RPC 2.0 sin dependencias, 11 tools)  │
└────────────────────────────────────────────────────────────────────────────┘
```

### Principios de Ingeniería
- **Cero contaminación del sistema:** el núcleo corre solo con la biblioteca estándar de Python 3.10+. Los motores de IA/audio (`faster-whisper`, `DeepFilterNet`) se descargan bajo demanda en directorios aislados del usuario (`~/.local/share/trilby/`).
- **Codificación de video en una sola pasada:** `trilby clip` limpia el audio y genera subtítulos *antes* de codificar el video una única vez (`libx264 -crf 18`), evitando pérdidas generacionales.
- **UI desacoplada del sistema operativo:** `trilby hub ui` (`:8765`) corre de forma independiente a Cockpit en cualquier sistema UNIX-like; la pestaña de Cockpit (`trilby hub cockpit install`) es una capa nativa opcional para Fedora/RHEL sobre la misma CLI.

---

## 2. Instalación y Estructura de Directorios

### Métodos de Instalación
1. **Fedora / Rocky 10 / AlmaLinux 10 / RHEL 10 (RPM nativo vía COPR):**
   ```bash
   sudo dnf copr enable trilby-project/trilby
   sudo dnf install trilby
   ```
2. **Cualquier distro Linux (`uv`):**
   ```bash
   uv tool install git+https://github.com/trilby-project/trilby.git
   ```
3. **Instalación editable desde código fuente:**
   ```bash
   git clone https://github.com/trilby-project/trilby.git
   cd trilby
   pip install --user --no-build-isolation --no-deps -e .
   ```

### Rutas del Sistema (XDG)

| Uso                                                                                 | Ruta                                                                    |
| :---------------------------------------------------------------------------------- | :---------------------------------------------------------------------- |
| Configuración del Hub (`mediamtx.yml`, `state.json`, `cameras.json`, `relays.json`) | `~/.config/trilby/hub/`                                                 |
| Logs de cada destino RTMP (`<destino>.log`)                                         | `~/.config/trilby/hub/relays/`                                          |
| Filtro de micrófono virtual en PipeWire                                             | `~/.config/pipewire/pipewire.conf.d/99-trilby-clean-mic.conf`           |
| Entorno Python 3.12 aislado de `faster-whisper`                                     | `~/.local/share/trilby/envs/transcribe/`                                |
| Binario nativo Rust `deep-filter` (~35 MB)                                          | `~/.local/share/trilby/bin/deep-filter`                                 |
| Plugin LADSPA de DeepFilterNet para PipeWire                                        | `~/.local/share/trilby/ladspa/libdeep_filter_ladspa.so`                 |
| Plugin nativo de Cockpit (usuario / sistema)                                        | `~/.local/share/cockpit/trilby-hub/` o `/usr/share/cockpit/trilby-hub/` |
| Carpeta de grabaciones `fMP4` por defecto                                           | `~/Vídeos/TrilbyHub/` (o `~/Videos/TrilbyHub/`)                         |

---

## 3. Referencia Completa de Comandos y Funcionamiento Interno

### 3.1 `trilby check`
Auditoría de solo lectura del sistema para producción audiovisual y broadcast.

```bash
trilby check          # Reporte legible con estados [OK], [WARN], [FAIL], [INFO]
trilby check --json   # Salida JSON estructurada (version + checks[])
```

**Qué audita internamente:**
- **SO y Sesión:** distribución, kernel, sesión gráfica (`Wayland` vs `X11`).
- **Audio PipeWire:** estado del servicio, frecuencia de muestreo (objetivo `48000 Hz`), *quantum* del buffer y latencia calculada en milisegundos (`quantum / rate * 1000`).
- **Codificación GPU por nodo DRM:** inspecciona cada `/dev/dri/renderD*` con `vainfo` para diferenciar GPUs con encoder HW (ej. Intel iHD QuickSync/VA-API) de silicio solo decodificador (ej. AMD Navi 24 / RX 6400), cruzando `ffmpeg -encoders` contra las capacidades reales del silicio.
- **Dispositivos V4L2:** detecta cámaras USB y capturadoras HDMI-a-USB conectadas y sus formatos (`YUYV`, `MJPEG`).
- **Herramientas y duplicados:** verifica OBS Studio, Kdenlive, Podman, Tailscale, Cockpit, MediaMTX/Restreamer/SRS, `melt`, Drift, Natron, HandBrake, Node.js y `uv`. Alerta instalaciones duplicadas RPM + Flatpak (ej. OBS) que mezclan perfiles o permisos.
- **Código de salida:** `0` si no hay ningún `FAIL`; `1` si existe al menos un `FAIL`.

---

### 3.2 `trilby transcribe`
Transcripción local con marcas de tiempo exactas por palabra mediante **`faster-whisper`** (CTranslate2 `int8`, `vad_filter=True`, `word_timestamps=True`).

```bash
trilby transcribe --install-env
trilby transcribe "/home/user/Vídeos/video.mp4" [opciones]
```

| Flag | Por defecto | Descripción |
| :--- | :--- | :--- |
| `--lang` | `es` | Código ISO del idioma hablado (`es`, `en`, `pt`, etc.). |
| `--model` | `small` | Modelo Whisper: `tiny`, `base`, `small`, `medium`, `turbo`, `large-v3`. |
| `--device` | `cpu` | Dispositivo de inferencia: `cpu`, `cuda`, `auto`. |
| `--compute-type` | `int8` | Precisión numérica: `int8`, `float16`, `float32`. |
| `--max-words` | `5` | Máximo de palabras por bloque en `.ass`. |
| `--json <ruta>` | `<entrada>.json` | Salida JSON con tiempos por palabra. |
| `--ass <ruta>` | `<entrada>.ass` | Subtítulo animado `.ass` con palabra activa en amarillo (`#FFE533`, BGR `&H0033E5FF&`). |
| `--srt <ruta>` | *(apagado)* | Salida opcional de subtítulos estáticos `.srt`. |
| `--burn [salida.mp4]` | *(apagado)* | Quema el `.ass` en un nuevo MP4 en una sola orden (defecto: `<video>_subs.mp4`). |
| `--install-env` | — | Crea entorno aislado Python 3.12 vía `uv` con `faster-whisper` y `av<17`. |

**Regeneración instantánea:** pasando un `.json` ya generado (`trilby transcribe video.json --max-words 3`) reconstruye el `.ass` / `.srt` al instante sin volver a correr Whisper.

---

### 3.3 `trilby audio`
Supresión de ruido vocal local con **DeepFilterNet v0.5.6** (binario nativo Rust musl de ~35 MB, MIT/Apache-2.0, sin PyTorch) + cadena broadcast de FFmpeg normalizada a **`-16 LUFS`** (`TP=-1.5 dB`, `LRA=9`).

```bash
trilby audio --install-env
trilby audio "/home/user/Vídeos/video.mp4" [opciones]
```

| Perfil (`--tone`) | Cadena interna en FFmpeg (después de DeepFilterNet) |
| :--- | :--- |
| `raw` | Ninguna (solo salida limpia de DeepFilterNet). |
| `natural` *(defecto)* | `highpass=f=70`, `acompressor` suave (`-20 dB`, `2.5:1`), `alimiter=-1.5 dB`, `loudnorm -16 LUFS`. |
| `warm` | `highpass=f=70`, EQ `+3.5 dB @ 120 Hz`, `+1.5 dB @ 220 Hz`, `-1.5 dB @ 4.5 kHz`, `acompressor` (`3.2:1`), `alimiter`, `loudnorm`. |
| `radio` | `highpass=f=70`, EQ `+7.0 dB @ 120 Hz`, `+2.5 dB @ 220 Hz`, `-3.0 dB @ 4.5 kHz`, `acompressor` (`4:1`), `alimiter`, `loudnorm`. |
| `compare` | Genera los 4 perfiles (`_raw`, `_natural`, `_warm`, `_radio`) sobre el mismo tramo para comparar con el oído. |

| Flag | Por defecto | Descripción |
| :--- | :--- | :--- |
| `--atten <dB>` | `85` | Límite máximo de atenuación de ruido en dB. Usá `85` para micrófono cercano; bajalo a `10–20` para voces lejanas en ambientes muy ruidosos o con eco. |
| `--keep-video` | *(apagado)* | Reempaqueta el audio limpio dentro del MP4 sin recodificar el video (`-c:v copy`). |
| `-s, --start` / `-t, --duration` | — | Recorta un tramo específico (segundos o `HH:MM:SS`). |
| `-o, --output` | *(auto)* | Ruta de salida personalizada. |

---

### 3.4 `trilby extract`
Extracción rápida de audio a **48 kHz** (estándar broadcast) desde cualquier video.

```bash
trilby extract "/home/user/Vídeos/video.mp4" [--format wav|mp3|opus|flac] [--mono] [-s INICIO] [-t DUR] [-o SALIDA]
```

---

### 3.5 `trilby mic`
Crea un micrófono virtual en tiempo real (**`Trilby Clean Mic`**) en **PipeWire** mediante `libpipewire-module-filter-chain` + `libdeep_filter_ladspa.so` y etapas opcionales de ecualización biquad nativas de PipeWire:

```bash
trilby mic on [--tone raw|warm|radio] [--atten 85]
trilby mic status
trilby mic off
trilby mic install
```

| Perfil (`--tone`) | Etapas Biquad Nativas en PipeWire |
| :--- | :--- |
| `raw` *(defecto)* | Solo supresión de ruido DeepFilterNet LADSPA. |
| `warm` | `bq_highpass` 75 Hz → `bq_peaking` +3.0 dB @ 135 Hz → `bq_highshelf` -1.2 dB @ 6 kHz. |
| `radio` | Curva inspirada en Shure SM7B: `bq_highpass` 80 Hz → `+4.5 dB @ 130 Hz` → `-2.0 dB @ 380 Hz` (limpieza de medios graves) → `+1.8 dB @ 3 kHz` (presencia) → `-2.5 dB @ 6 kHz` (agudos sedosos). |

**Notas operativas:**
- Escribe `~/.config/pipewire/pipewire.conf.d/99-trilby-clean-mic.conf` y reinicia `pipewire`, `pipewire-pulse` y `wireplumber`.
- En **OBS Studio**, elegí **`Trilby Clean Mic`** desde **Captura de entrada de audio (PulseAudio)** (corre nativo sobre `pipewire-pulse` en mono con mínimo uso de CPU).
- Aplicaciones Flatpak (navegadores, OBS Flatpak) abiertas *antes* de correr `trilby mic on` deben reiniciarse una vez para detectar el nuevo nodo de PipeWire.

---

### 3.6 `trilby hub`
Controlador portable de ingesta broadcast, grabación `fMP4`, gestión de cámaras IP, mosaico Multiview, multistreaming RTMP y pestaña nativa en Cockpit sobre **MediaMTX** (MIT).

#### Ciclo de Vida Base
```bash
trilby hub up [--runtime auto|podman|native] [--recordings-dir RUTA] [--segment 10m] [--retention 0s]
trilby hub status [--json]
trilby hub urls [stream]
trilby hub record <stream> <on|off>
trilby hub segment <5m|10m|15m|30m|1h>
trilby hub ui [--host 127.0.0.1] [--port 8765]
trilby hub stop
```

- **`fMP4` resistente a cortes:** MediaMTX escribe fragmentos cada `1s` (`recordPartDuration: 1s`) agrupados en bloques (`recordSegmentDuration`, por defecto `10m`, modificable en vivo con `trilby hub segment` o el selector de la UI). Ante un corte de luz se pierde como máximo ~1 segundo sin corromper el archivo.
- **Ciclo de vida desacoplado:** cerrar `trilby hub ui` con `Ctrl+C` **no** detiene MediaMTX ni corta grabaciones. Correr `trilby hub stop` apaga MediaMTX **y** detiene limpiamente todos los relays RTMP activos.
- **Seguridad del panel web (`:8765`):** cada acción de control exige un token aleatorio por sesión incrustado en la página (`X-Trilby-Token`), un cuerpo `Content-Type: application/json` y un `Host`/`Origin` permitido; las respuestas llevan una Content-Security-Policy estricta. Los archivos de configuración en `~/.config/trilby/hub/` son solo del dueño (`0700`/`0600`). Con `--host 0.0.0.0` el panel solo se sirve en la URL `http://<ip-lan>:8765/?key=...` que se imprime en consola (clave nueva en cada arranque); quien tenga esa URL controla el Hub, así que para acceso remoto preferí Cockpit (`:9090`, con login), Tailscale o un túnel SSH.

#### Cámaras IP (Pull RTSP / SRT / RTMP / HTTP)
```bash
trilby hub add <nombre> "<url_fuente>" [--retention 7d] [--record] [--always-on]
trilby hub cameras [--json]
trilby hub remove <nombre>
```
- Se guarda en `~/.config/trilby/hub/cameras.json` y se inyecta en caliente en MediaMTX vía `POST /v3/config/paths/add/<nombre>` (sin reiniciar).
- Duraciones cómodas como `7d` se normalizan automáticamente a formato Go/MediaMTX (`168h`).
- Activar `--record` fuerza automáticamente `sourceOnDemand: no` para grabar 24/7 aunque no haya nadie mirando.
- Las contraseñas en URLs (`rtsp://user:clave@...`) se enmascaran (`rtsp://user:***@...`) en consola, JSON y UI web.

#### Multistreaming RTMP (`trilby hub relay`)
```bash
trilby hub relay add <nombre> <stream> "<url_rtmp_con_clave>" [--audio-copy]
trilby hub relay start <nombre>
trilby hub relay stop <nombre>
trilby hub relay list [--json]
trilby hub relay remove <nombre>
```
- Lanza un proceso `ffmpeg` independiente en el host tomando `rtsp://127.0.0.1:8554/<stream>` por loopback TCP:
  - **Video:** `-c:v copy` (~0 % de CPU/GPU, sin pérdida de calidad).
  - **Audio:** `-c:a aac -b:a 160k -ar 48000` por defecto (~0.5 % CPU) para garantizar compatibilidad total con YouTube, Twitch, Cloudflare Stream, Bunny Stream y Kick incluso cuando OBS envía **Opus** para WebRTC. Usá `--audio-copy` si tu fuente ya viene en AAC.
- **Cálculo de ancho de banda:** el tráfico de subida se suma por cada destino activo (ej. un stream de 6 Mbps enviado a 3 plataformas simultáneas consume `6 × 3 = 18 Mbps` de subida).
- Las claves de transmisión se enmascaran automáticamente (`rtmp://.../live2/***xxxx`). Los logs por destino se guardan en `~/.config/trilby/hub/relays/<nombre>.log`.

#### Plugin Nativo de Cockpit (Fedora / RHEL)
```bash
trilby hub cockpit install [--system]
trilby hub cockpit status
trilby hub cockpit uninstall [--system]
```
- Instala `manifest.json` + `index.html` en `~/.local/share/cockpit/trilby-hub/` (o `/usr/share/cockpit/trilby-hub/` con `--system`).
- Opera directamente a través de la sesión autenticada de Cockpit (`cockpit.spawn`), por lo que **`https://localhost:9090/trilby-hub` funciona sin necesidad de correr `trilby hub ui` (`:8765`)**.

---

### 3.7 `trilby clip`
Generador vertical `1080×1920` (`9:16`) en una sola pasada de video para YouTube Shorts, Instagram Reels y TikTok.

```bash
trilby clip "/home/user/Vídeos/video.mp4" -s 120 -t 35 [opciones]
```

| Flag | Por defecto | Descripción |
| :--- | :--- | :--- |
| `--layout` | `crop` | `crop` (recorte centrado `1080×1920`) o `blur` (cuadro `16:9` completo sobre fondo difuminado). |
| `--sharpen <0.0–1.0>` | `0.35` (`crop`), `0.0` (`blur`) | Escalado Lanczos + *Contrast Adaptive Sharpening* (`cas` de AMD FidelityFX). Poné `0` para desactivar. |
| `--clean-audio` | *(apagado)* | Limpia la voz con DeepFilterNet + cadena de tono antes de renderizar. |
| `--audio-tone` | `natural` | `raw`, `natural`, `warm`, `radio`. |
| `--atten <dB>` | `85` | Atenuación de ruido de DeepFilterNet al usar `--clean-audio`. |
| `--subs` | *(apagado)* | Transcribe el recorte y quema `.ass` en zona segura vertical (`PlayRes 1080×1920`, `font_size=76`, `margin_v=340`). |
| `--lang` / `--model` / `--max-words` | `es` / `small` / `3` | Idioma, modelo Whisper y palabras por bloque. |

---

### 3.8 `trilby mcp`
Servidor **Model Context Protocol (MCP)** sin dependencias externas sobre `stdin`/`stdout` (JSON-RPC 2.0, `protocolVersion: 2024-11-05`).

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

**Herramientas expuestas (11):**
`trilby_check`, `trilby_transcribe`, `trilby_audio`, `trilby_extract`, `trilby_mic_status`, `trilby_hub_status`, `trilby_hub_record`, `trilby_hub_add_camera`, `trilby_hub_remove_camera`, `trilby_hub_relay`, `trilby_clip`.

---

## 4. Red, Puertos y Producción Remota

| Puerto | Protocolo | Alcance | Función |
| :--- | :--- | :--- | :--- |
| `9997` | HTTP (API REST) | Solo `127.0.0.1` | API interna de control de MediaMTX (nunca expuesta a la red). |
| `8765` | HTTP (Web UI) | `127.0.0.1` (defecto) | Panel web independiente de Trilby Hub y Multiview. |
| `9090` | HTTPS (Cockpit) | Host | Consola web nativa de Fedora/RHEL (`/trilby-hub`). |
| `8890` | UDP (SRT) | Todas las interfaces | Ingesta de baja latencia desde OBS, móviles o nodos Tailscale. |
| `8554` | TCP/UDP (RTSP) | Todas las interfaces | Lectura local en OBS (`rtsp://127.0.0.1:8554/<stream>`) y cámaras IP. |
| `1935` | TCP (RTMP) | Todas las interfaces | Ingesta RTMP clásica (ej. retorno de señal `pgm` desde OBS). |
| `8889` / `8189` | HTTP + UDP/TCP | Todas las interfaces | Preview WebRTC (`~0.2 s`) y publicación WHIP. |
| `8888` | HTTP (LL-HLS) | Todas las interfaces | Preview Low-Latency HLS universal (`~2 s`, compatible con AAC). |

### Cámaras IP Remotas sin Abrir Puertos (Tailscale Subnet Router)
Para capturar cámaras IP desde otra locación sin colocar una PC en el sitio ni abrir puertos en el router:
1. Activá **Tailscale** en un router con OpenWrt (ej. GL.iNet) en el sitio remoto con **Subnet Routing** habilitado (anunciando la subred de las cámaras, ej. `192.168.8.0/24`).
2. Asigná IPs fijas por DHCP a las cámaras y aprobá la ruta en la consola de Tailscale.
3. Desde tu estación de estudio con Tailscale + Trilby Hub, agregá cada cámara directo por su IP local remota:
   ```bash
   trilby hub add cam_remota "rtsp://admin:CLAVE@192.168.8.50:554/stream1" --retention 7d
   ```

---

## 5. Guía de Resolución de Problemas (Troubleshooting)

- **El preview WebRTC muestra `peer connection closed`:**
  - Verificá que OBS esté usando audio **Opus** y **`B-Frames: 0`** (WebRTC no admite AAC ni B-frames). Como alternativa inmediata, usá **HLS** (`:8888`), compatible con AAC y B-frames.
  - Al mirar desde la misma PC, usá `127.0.0.1` / `localhost` para evitar que `firewalld` bloquee UDP `8189`.
- **`Trilby Clean Mic` no aparece en el navegador o en OBS Flatpak tras correr `trilby mic on`:**
  - Cerrá y volvé a abrir la app Flatpak para que reconecte con PipeWire. En OBS, usá **Captura de entrada de audio (PulseAudio)**.
- **`trilby clip --clean-audio` corta voces lejanas en ambientes ruidosos:**
  - El valor por defecto `--atten 85` está pensado para micrófono cercano. Bajalo en exteriores o gimnasios: `--clean-audio --atten 15`.
- **`trilby hub relay start <nombre>` falla enseguida:**
  - Verificá que el stream origen (ej. `cam1`) esté **LIVE** en `trilby hub status`, revisá tu URL RTMP + clave y mirá el log exacto en `~/.config/trilby/hub/relays/<nombre>.log`.
- **Error de codificación por hardware en PCs con doble GPU:**
  - Corré `trilby check` para identificar qué nodo `/dev/dri/renderD*` tiene encoder VA-API H.264/HEVC y elegí ese dispositivo en OBS/FFmpeg.
