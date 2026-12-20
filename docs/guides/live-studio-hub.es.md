> [English](live-studio-hub.md) | **Español**

# Guía paso a paso: Vivo, Multistream y Cámaras IP con `trilby hub`

Esta guía explica el flujo completo desde cero para salir en vivo con **OBS Studio**, **Trilby Hub** (MediaMTX), **Cockpit**, **Multistream (RTMP)** y **Cámaras IP**.

---

## 1. Encender Trilby Hub (elegí tu panel de control)

### Opción A — Adentro de Cockpit (recomendado en Fedora / Rocky)
Instalá la pestaña nativa una sola vez (sin `sudo`):
```bash
trilby hub cockpit install
```
Abrí **`https://localhost:9090/trilby-hub`**, hacé clic en **Start Hub** y listo. **No** hace falta abrir `trilby hub ui` en una terminal.

### Opción B — Panel web independiente (sin Cockpit / cualquier sistema tipo UNIX)
```bash
trilby hub ui
```
Abrí **`http://127.0.0.1:8765`** y hacé clic en **Start Hub** (o corré `trilby hub up` por terminal).

---

## 2. Enviar señal desde OBS Studio hacia Trilby Hub

1. En **OBS Studio → Ajustes → Emisión**:
   - **Servicio:** `Personalizado...`
   - **Servidor:** `srt://127.0.0.1:8890?streamid=publish:cam1&pkt_size=1316`
   - **Clave de retransmisión:** *(dejar vacía)*
2. En **OBS Studio → Ajustes → Salida → Emisión**:
   - **Codificador de video:** H.264 por hardware (ej. `QuickSync H.264` o `FFmpeg VA-API H.264`) con **`B-Frames: 0`**.
   - **Codificador de audio:** `Opus` (para preview WebRTC instantáneo de ~0.2 s) o `AAC` (funciona en LL-HLS ~2 s).
3. Clic en **Iniciar transmisión** en OBS.
4. En 1 segundo `cam1` aparece **LIVE** en **Studio & Streams** y en **Multiview Mosaic**.

---

## 3. Grabar en bloques `fMP4` a prueba de cortes

1. En **Studio & Streams**, elegí el tamaño de bloque **fMP4 block** (`5m`, `10m`, `15m`, `30m`, `1h`):
   - **`10m` / `15m`**: ideal si querés ir recortando Shorts mientras sigue el vivo.
   - **`30m` / `1h`**: menos archivos sueltos para archivar y editar luego en Kdenlive / Drift.
2. Hacé clic en **`REC (fMP4)`** al lado de `cam1` (o corré `trilby hub record cam1 on`).
3. Los videos se guardan en `~/Vídeos/TrilbyHub/cam1/`. Aunque se corte la luz, `fMP4` no se corrompe (como máximo perdés ~1 segundo).

---

## 4. Salir en vivo (Multistream) a YouTube, Twitch, Cloudflare o Kick

Trilby Hub toma tu señal local y la empuja a uno o varios destinos RTMP a la vez usando `ffmpeg -c:v copy` (~0 % de CPU en video) + audio AAC (compatible con todas las plataformas incluso si OBS manda Opus para WebRTC):

### Desde el panel web (`:8765`) o Cockpit (`:9090`)
1. Entrá a la pestaña **Multistream (RTMP)**.
2. Completá:
   - **Destination Name:** ej. `youtube` (o `twitch`, `cloudflare`)
   - **Source Stream:** `cam1`
   - **RTMP Server URL + Stream Key:** ej. `rtmp://a.rtmp.youtube.com/live2/xxxx-xxxx-xxxx`
3. Clic en **Add Destination**, y cuando `cam1` esté **LIVE**, tocá **START LIVE**.
4. Repetí el paso para agregar una segunda plataforma y transmitir en simultáneo.

### Desde la terminal
```bash
trilby hub relay add youtube cam1 "rtmp://a.rtmp.youtube.com/live2/TU_CLAVE"
trilby hub relay add twitch cam1 "rtmp://live.twitch.tv/app/TU_CLAVE"

trilby hub relay start youtube
trilby hub relay start twitch
trilby hub relay list

trilby hub relay stop youtube
```

---

## 5. Sumar Cámaras IP (RTSP / SRT) y ver el Multiview

1. Desde la pestaña **IP Cameras** o por terminal:
   ```bash
   trilby hub add cam_patio "rtsp://admin:CONTRASEÑA@192.168.0.50:554/stream1" --retention 7d --record
   ```
   - `--retention 7d`: borra automáticamente grabaciones más viejas que 7 días (`168h`). Usá `0s` para conservar todo.
   - `--record`: graba 24/7 en `fMP4`.
2. Entrá a la pestaña **Multiview Mosaic** para ver todas tus cámaras y streams de OBS en vivo en grilla `1×1`, `2×2` o `3×3`.
