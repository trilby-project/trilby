Name:           trilby
Version:        0.9.7
Release:        1%{?dist}
Summary:        Open audiovisual engineering CLI for Fedora and the RPM ecosystem

License:        Apache-2.0
URL:            https://github.com/trilby-project/trilby
Source0:        %{url}/archive/v%{version}/%{name}-%{version}.tar.gz

BuildArch:      noarch

BuildRequires:  python3-devel
BuildRequires:  pyproject-rpm-macros
BuildRequires:  python3dist(setuptools)
BuildRequires:  python3dist(pytest)

Requires:       python3 >= 3.10
Recommends:     ffmpeg-free
Recommends:     pipewire-utils
Recommends:     podman
Recommends:     libva-utils
Recommends:     v4l-utils
Recommends:     uv

%description
Trilby is an open audiovisual production, broadcast ingest, and AI/MCP
automation CLI built for Fedora and the RPM ecosystem.

Includes:
- trilby check: read-only PipeWire, Wayland, multi-GPU VA-API, V4L2, and Hub diagnostics
- trilby transcribe: local word-level transcription and animated .ass subtitles (faster-whisper)
- trilby audio: local voice noise suppression (DeepFilterNet) and broadcast tone presets
- trilby extract: fast 48 kHz audio extraction from video
- trilby mic: real-time virtual clean microphone on PipeWire
- trilby mcp: zero-dependency JSON-RPC 2.0 MCP server over stdio
- trilby hub: portable MediaMTX broadcast ingest controller (fMP4 + WebRTC/LL-HLS + Web UI)
- trilby clip: single-pass 9:16 vertical clip generator (crop/blur + clean audio + subs)

Note: Optional AI/audio engines (faster-whisper, DeepFilterNet) are downloaded
on demand into the user's home directory via `trilby transcribe --install-env`
and `trilby audio --install-env`.

%prep
%autosetup -n %{name}-%{version}

%generate_buildrequires
%pyproject_buildrequires

%build
%pyproject_wheel

%install
%pyproject_install
%pyproject_save_files trilby
# Install native Fedora/RHEL Cockpit tab automatically into /usr/share/cockpit/trilby-hub
PYTHONPATH=%{buildroot}%{python3_sitelib} %{python3} -c "from pathlib import Path; from trilby.cockpit_plugin import cockpit_install; raise SystemExit(cockpit_install(target_dir=Path('%{buildroot}%{_datadir}/cockpit/trilby-hub')))"

%check
%pyproject_check_import trilby
if [ -d tests ]; then
    %pytest -v
fi

%files -f %{pyproject_files}
%license LICENSE
%doc README.md README.es.md AGENTS.md CONTRIBUTING.md CONTRIBUTING.es.md
%doc docs/MANIFESTO.md docs/MANIFESTO.es.md docs/guides docs/manual
%{_bindir}/trilby
%{_datadir}/cockpit/trilby-hub/

%changelog
* Wed Dec 23 2026 Trilby Project <trilbynews@gmail.com> - 0.9.7-1
- Add `trilby_hub_markers` and `trilby_hub_usb` MCP tools (13 tools total) with strict schema validation
- Validate `trilby audio --tone` preset up front before running DeepFilterNet
- Rewrite `.mp3` output paths to `.m4a` with a warning when `libmp3lame` is absent (`ffmpeg-free`)
- Clean up Cockpit directory ownership in `trilby.spec` and add `Recommends: uv`
* Tue Dec 22 2026 Trilby Project <trilbynews@gmail.com> - 0.9.6-1
- Stitch previous fMP4 block automatically when Cue Marker pre-roll crosses a block boundary
- Fix RTMP relay supervisor lifecycle (clean process-group stop on URL update and remove)
- Protect process termination against PID reuse (/proc/<pid>/stat starttime) and add SIGTERM-to-SIGKILL escalation
- Require mandatory SHA-256 verification on downloaded DeepFilterNet binaries (reject unpinned architectures)
- Harden Hub HTTP UI (thread-safe output capture, strict JSON booleans, RFC 9110 Range 206/416, socket timeouts)
- Add transactional JSON updates with corrupt-file quarantine, 15s TTL V4L2/PipeWire discovery cache, and MCP schema validation
* Mon Dec 21 2026 Trilby Project <trilbynews@gmail.com> - 0.9.5-1
- Add direct V4L2 USB webcam & HDMI-to-USB capture ingest (`trilby hub add-usb` / `usb` + Cameras UI) with automatic VA-API/NVENC/CPU encoding
- Unify primary action buttons (`Apply`, `Add`, `Render Clip`) on the glowing green console style
* Mon Dec 21 2026 Trilby Project <trilbynews@gmail.com> - 0.9.4-1
- Add auto-reconnecting RTMP relay supervisor with exponential backoff and live RECONNECTING status
- Add Clean Audio toggle and in-browser Clip Preview modal (Range streaming + Cockpit binary blob)
- Add Continuous (24h) REC block option, color-coded stream action buttons, and auto-installed Cockpit plugin in RPM
* Mon Dec 21 2026 Trilby Project <trilbynews@gmail.com> - 0.9.3-1
- Add live HH:MM:SS timers for Hub uptime, LIVE/REC streams, and RTMP multistream relays
- Add live cue markers (`trilby hub mark`/`markers` + UI `★ Mark`) with configurable pre-roll for `trilby clip`
- Unify Start/Stop Hub into a single dynamic toggle button and add Tailscale WebRTC Preview URL
* Sat Dec 19 2026 Trilby Project <trilbynews@gmail.com> - 0.9.2-1
- Split hub into focused modules with a single shared XSS-free UI for :8765 and Cockpit
- Harden web panel (CSRF token, Host/Origin checks, CSP, body limits) and private config storage (0700/0600, atomic writes)
- Prevent MediaMTX YAML injection, mask stream keys and URL tokens, reap zombie relay processes
- Verify SHA-256 of downloaded DeepFilterNet binaries; libopenh264 fallback for ffmpeg-free
- Fix audio --keep-video trimming, subtitle burn on paths with quotes/brackets, MCP stdout isolation
- Add security and regression test suite
* Sat Dec 19 2026 Trilby Project <trilbynews@gmail.com> - 0.9.0-1
- Add RTMP multistreaming (trilby hub relay), live fMP4 block size selector, and step-by-step user guides
* Wed Dec 16 2026 Trilby Project <trilbynews@gmail.com> - 0.8.0-1
- Add IP camera RTSP/SRT pull management with disk retention, live Multiview mosaic, native Cockpit plugin, and clip --atten/--sharpen
* Wed Dec 16 2026 Trilby Project <trilbynews@gmail.com> - 0.7.0-1
- Initial Fedora RPM package for Trilby v0.7.0
