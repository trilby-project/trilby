# AGENTS.md — Instrucciones para agentes IA en Trilby

Este archivo define el contexto técnico, los comandos disponibles y las reglas obligatorias para cualquier agente de IA (Antigravity, Claude, Codex/ChatGPT, OpenCode, Cursor, etc.) que trabaje con o sobre el repositorio **Trilby**.

---

## 1. Qué es este repositorio

**Trilby** es una CLI de código abierto (licencia Apache 2.0) orientada a ingeniería de producción audiovisual y broadcast sobre **Fedora y el ecosistema RPM**.

- **Núcleo CLI sin dependencias externas:** el paquete base (`src/trilby/`) usa exclusivamente la biblioteca estándar de Python 3.10+.
- **Dependencias pesadas de IA aisladas:** motores como `faster-whisper` se gestionan en entornos virtuales aislados con `uv` bajo `~/.local/share/trilby/envs/` para no contaminar el Python del sistema.

### Estructura del código

```text
trilby/
├── docs/MANIFESTO.md        # Manifiesto público oficial
├── src/trilby/
│   ├── __init__.py          # Versión del paquete
│   ├── __main__.py          # Entry point `python3 -m trilby`
│   ├── cli.py               # Parser de comandos y salida ANSI/JSON
│   ├── check.py             # Diagnóstico solo lectura (`trilby check`)
│   ├── transcribe.py        # Transcripción + subtítulos .ass/.srt + --burn
│   └── audio.py             # Limpieza y restauración de voz (`trilby audio`)
├── pyproject.toml
├── README.md
└── LICENSE
```

---

## 2. Comandos disponibles (`trilby`)

Antes de asumir flags, ejecutá `trilby --help` o `trilby <subcomando> --help`.

### `trilby check`
Audita el sistema en modo solo lectura (Fedora/RPM, Wayland, PipeWire, VA-API por nodo `/dev/dri/renderD*`, encoders reales de FFmpeg cruzados con GPU, cámaras V4L2, duplicados RPM/Flatpak, servidores Hub en Podman/Docker y runtime MCP).

```bash
trilby check
trilby check --json
```

### `trilby transcribe`
Transcribe audio/video localmente con `faster-whisper` (`word_timestamps=True`, `vad_filter=True`).

```bash
# Instalar entorno aislado (una sola vez por máquina, requiere uv)
trilby transcribe --install-env

# Uso por defecto: genera <video>.json y <video>.ass (resaltado por palabra, 5 palabras/bloque) en la misma carpeta
trilby transcribe "/home/user/Vídeos/video.mp4"

# Regenerar .ass instantáneamente desde un .json ya existente sin volver a correr Whisper
trilby transcribe "/home/user/Vídeos/video.json" --max-words 4

# Transcribir y quemar subtítulos .ass en un nuevo MP4 (<video>_subs.mp4)
trilby transcribe "/home/user/Vídeos/video.mp4" --burn

# Opciones útiles: --lang es|en|pt, --model small|turbo|medium|large-v3, --srt <ruta>, --max-words <N>
```

### `trilby audio`
Limpia y restaura voz localmente con dos motores open source (`fast` → DeepFilterNet; `studio` → resemble-enhance) + cadena broadcast en FFmpeg (`-16 LUFS`), y modo `compare` para pruebas A/B.

```bash
# Instalar motores aislados (fast, studio o all)
trilby audio --install-env fast
trilby audio --install-env studio

# Limpiar audio o comparar ambos motores en 15 segundos
trilby audio "/home/user/Vídeos/video.mp4" --mode fast
trilby audio "/home/user/Vídeos/video.mp4" --mode studio --keep-video
trilby audio "/home/user/Vídeos/video.mp4" --mode compare -s 0 -t 15
```

---

## 3. Reglas obligatorias para agentes

1. **Timestamps exactos, nunca de oído:** para subtítulos, cortes o sincronización de textos sobre voz, usar siempre `trilby transcribe` (`word_timestamps=True`) o el `.json` generado. Nunca estimar tiempos manualmente.
2. **Confirmar antes de exportar o quemar video:** avanzar con diagnóstico, transcripción y armado de subtítulos/edición, pero **pedir confirmación explícita al usuario antes de ejecutar renders o exportaciones finales de video** (`--burn` o `ffmpeg`).
3. **Cero dependencias obligatorias en el core:** no agregar librerías de terceros como dependencia obligatoria en `pyproject.toml` para comandos base como `trilby check`. Cualquier dependencia pesada (IA/ML) debe ir aislada vía `uv` o contenedor Podman.
4. **Precisión en diagnósticos de hardware:** al agregar checks en `check.py`, cruzar siempre las capacidades reportadas por software (ej. `ffmpeg -encoders`) con el hardware real detectado (`vainfo --display drm --device /dev/dri/renderD*`, `nvidia-smi`). Nunca emitir falsos positivos.
5. **Documentación pública limpia:**
   - Usar siempre rutas genéricas en ejemplos (`/home/user/Vídeos/video.mp4`), nunca rutas personales locales.
   - Mantener tono sobrio y técnico enfocado en excelencia de ingeniería y resultados verificables. No documentar ni prometer funcionalidades que todavía no existen en el código.
   - No mezclar archivos temporales, logs ni videos de prueba dentro del repositorio Git.
