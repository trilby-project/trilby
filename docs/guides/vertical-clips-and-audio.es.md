> [English](vertical-clips-and-audio.md) | **Español**

# Guía paso a paso: Micrófono Limpio en Vivo, Audio, Subtítulos y Shorts Verticales

Flujo práctico para **`trilby mic`**, **`trilby audio`**, **`trilby transcribe`** y **`trilby clip`**.

---

## 1. Micrófono virtual limpio en vivo (`trilby mic`)
Elimina ruidos de teclado, ventiladores y zumbidos en tiempo real en OBS, Discord, Meet y Zoom sobre PipeWire:

```bash
# Solo limpieza de ruido
trilby mic on

# Limpieza + ecualización cálida tipo estudio (inspirada en Shure SM7B)
trilby mic on --tone warm
trilby mic on --tone radio

# Ver estado o desactivar
trilby mic status
trilby mic off
```
Elegí **`Trilby Clean Mic`** como entrada de audio en OBS (*Captura de entrada de audio PulseAudio*) o en tu navegador.

---

## 2. Limpieza de voz en posproducción (`trilby audio`)
Instalá DeepFilterNet una sola vez (~35 MB, binario nativo Rust sin PyTorch):
```bash
trilby audio --install-env
```
Limpiá cualquier audio o video:
```bash
# Perfil 'natural' por defecto (-16 LUFS) -> video_natural.mp3
trilby audio "/home/user/Vídeos/video.mp4"

# Devolver el mismo video con el audio ya limpio (sin recodificar video) -> video_natural.mp4
trilby audio "/home/user/Vídeos/video.mp4" --keep-video

# Comparar los 4 tonos (raw, natural, warm, radio) en 15 segundos
trilby audio "/home/user/Vídeos/video.mp4" --tone compare -s 0 -t 15

# Limpieza suave para audios ambientales/exteriores ruidosos (ej. cancha o calle)
trilby audio "/home/user/Vídeos/video.mp4" --atten 15 --tone natural
```

---

## 3. Transcripción local y subtítulos animados (`trilby transcribe`)
Instalá el entorno aislado de `faster-whisper` una sola vez:
```bash
trilby transcribe --install-env
```
Generá `.json` + `.ass` animado por palabra (o quemalo directo en un MP4):
```bash
trilby transcribe "/home/user/Vídeos/video.mp4" --lang es
trilby transcribe "/home/user/Vídeos/video.mp4" --lang es --burn
```

---

## 4. Recortes verticales 9:16 para Shorts / Reels (`trilby clip`)
Exportá un MP4 vertical `1080×1920` en una sola pasada de video:

```bash
# Recorte centrado + voz limpia + subtítulos verticales animados
trilby clip "/home/user/Vídeos/video.mp4" -s 120 -t 35 --layout crop --clean-audio --subs

# Cuadro 16:9 entero sobre fondo difuminado (ideal para tutoriales o pantallas)
trilby clip "/home/user/Vídeos/video.mp4" -s 120 -t 35 --layout blur --clean-audio --subs

# Ajustar atenuación de ruido en exteriores o nitidez del recorte (0.0 - 1.0)
trilby clip "/home/user/Vídeos/video.mp4" -s 0 -t 25 --clean-audio --atten 20 --sharpen 0.5 --subs
```
