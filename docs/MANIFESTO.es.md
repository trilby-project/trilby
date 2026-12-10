> [English](MANIFESTO.md) | **Español**

# Trilby

**Ingeniería abierta para la producción audiovisual.**

Trilby desarrolla flujos de trabajo, herramientas e infraestructura para producir, transmitir y automatizar contenido audiovisual con estándar profesional, sin depender de ecosistemas cerrados ni quedar cautivo de suites privativas como Adobe Premiere o Final Cut Pro.

---

## Qué hacemos

Trilby opera en dos frentes inseparables:

1. **Ingeniería y laboratorio multimedia**  
   Diseñamos entornos reproducibles, pipelines de automatización con inteligencia artificial y herramientas propias sobre software libre para cubrir todo el ciclo de producción: ingesta, audio, transmisión, edición y renderizado.
2. **Divulgación técnica basada en producción real**  
   Publicamos análisis, benchmarks, guías y novedades nacidas directamente de lo que construimos y operamos. No escribimos sobre teoría: cada pieza que publicamos se produce dentro del propio entorno de Trilby.

---

## Arquitectura y criterio técnico

Construimos sobre la línea tecnológica de **Fedora** y el ecosistema **RPM**, elegidos por su cercanía a la vanguardia del kernel, la solidez de su stack multimedia moderno y su capacidad de escalar hacia entornos productivos exigentes.

Nuestro enfoque técnico se apoya en cuatro pilares:

- **Stack de sistema moderno:** Wayland, PipeWire de baja latencia, captura V4L2, aceleración por hardware sobre DRM/VA-API y contenedores reproducibles con Podman.
- **Transmisión e ingesta en red:** flujos optimizados con OBS Studio, protocolos de transporte de baja latencia (SRT, WebRTC, RTSP) y arquitectura local sin dependencia innecesaria de servicios en la nube.
- **Procesamiento de audio y video automatizado:** herramientas propias en Python para limpieza y normalización de sonido, subtitulado local y generación programática de video.
- **Control agéntico y formatos abiertos:** integración de agentes de IA mediante **MCP (Model Context Protocol)**, editores preparados para automatización como **Drift** y **Kdenlive**, y estándares abiertos (XML/MLT, FFmpeg, subtítulos ASS/SRT y ecosistemas modernos como Remotion), llevando la edición y el montaje al terreno del código.

---

## Código y comunidad

A través de nuestros repositorios en **GitHub** compartimos código, scripts, configuraciones de entorno, conectores MCP y documentación técnica abierta. Creemos que la excelencia técnica se demuestra con herramientas que cualquiera puede auditar, reproducir y llevar a producción.

**Menos dependencia. Más control técnico. Mejor producción.**

---

**Contacto:** trilbynews@gmail.com
