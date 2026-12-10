> **English** | [Español](MANIFESTO.es.md)

# Trilby

**Open engineering for audiovisual production.**

Trilby builds workflows, tools, and infrastructure to produce, stream, and automate audiovisual content to professional standards — without relying on closed ecosystems or getting locked into proprietary suites like Adobe Premiere or Final Cut Pro.

---

## What we do

Trilby operates on two inseparable fronts:

1. **Multimedia engineering and lab**  
   We design reproducible environments, AI automation pipelines, and purpose-built open tools covering the full production lifecycle: ingest, audio cleanup, live streaming, editing, and rendering.
2. **Technical publishing grounded in real production**  
   We publish analyses, benchmarks, guides, and updates born directly from what we build and run. We do not write about theory: every piece we publish is produced inside Trilby's own stack.

---

## Architecture and technical principles

We build on the **Fedora** technological line and the **RPM** ecosystem, chosen for their proximity to upstream kernel innovation, the maturity of their modern multimedia stack, and their ability to scale into demanding production environments.

Our technical approach rests on four pillars:

- **Modern system stack:** Wayland, low-latency PipeWire, V4L2 capture, hardware acceleration over DRM/VA-API, and reproducible containers with Podman.
- **Network ingest and streaming:** tuned OBS Studio workflows, low-latency transport protocols (SRT, WebRTC, RTSP), and local-first architecture without unnecessary cloud dependencies.
- **Automated audio and video processing:** purpose-built tools for local voice noise removal and loudness normalization, word-level transcription, and programmatic video generation.
- **Agentic control and open formats:** AI agent integration via **MCP (Model Context Protocol)**, automation-ready editors such as **Drift** and **Kdenlive**, and open standards (XML/MLT, FFmpeg, ASS/SRT subtitles, and modern ecosystems like Remotion), bringing editing and assembly into code.

---

## Code and community

Through our **GitHub** repositories we share code, environment configurations, MCP connectors, and open technical documentation. Technical excellence is proven with tools anyone can audit, reproduce, and take into production.

**Less lock-in. More technical control. Better production.**

---

**Contact:** trilbynews@gmail.com
