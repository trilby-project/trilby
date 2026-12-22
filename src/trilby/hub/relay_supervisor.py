"""Auto-reconnecting RTMP relay supervisor for Trilby Hub (`python3 -m trilby.hub.relay_supervisor <name>`).

Runs detached in its own session (`start_new_session=True`), keeps `ffmpeg -c:v copy` alive
across transient network/platform drops with exponential backoff (2s -> 4s -> 8s -> 15s -> 30s),
and terminates its child `ffmpeg` cleanly on SIGTERM/SIGINT.
"""

from __future__ import annotations

import contextlib
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from trilby.hub.storage import (
    RELAYS_FILE,
    RELAYS_LOG_DIR,
    _load_relays,
    _validate_stream_name,
    open_private_log,
    update_json_dict,
)
from trilby.hub.streams import _build_relay_ffmpeg_cmd

_BACKOFF_STEPS = (2, 4, 8, 15, 30)
_STABLE_RESET_SEC = 30.0


def _update_relay_state(
    name: str,
    relays_file: Path | None,
    *,
    status: str,
    restarts: int,
    last_error: str | None = None,
    clear_pid: bool = False,
) -> None:
    target = relays_file or RELAYS_FILE

    def _mutate(relays: dict) -> dict:
        cfg = relays.get(name)
        if not isinstance(cfg, dict):
            return relays
        cfg["status"] = status
        cfg["restarts"] = restarts
        cfg["last_error"] = last_error
        if clear_pid:
            cfg["pid"] = None
            cfg["proc_starttime"] = None
            cfg["started_at"] = None
        return relays

    with contextlib.suppress(OSError, ValueError):
        update_json_dict(target, _mutate)


def run_supervisor(name: str, relays_file: Path | None = None) -> int:
    try:
        name = _validate_stream_name(name)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    stop_requested = False
    child_proc: subprocess.Popen | None = None

    def _handle_stop(_signum, _frame) -> None:
        nonlocal stop_requested
        stop_requested = True
        if child_proc is not None and child_proc.poll() is None:
            with contextlib.suppress(OSError):
                child_proc.terminate()

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        _update_relay_state(name, relays_file, status="stopped", restarts=0, last_error="ffmpeg not found", clear_pid=True)
        return 1

    log_file = RELAYS_LOG_DIR / f"{name}.log"
    restarts = 0
    backoff_idx = 0

    while not stop_requested:
        relays = _load_relays(relays_file=relays_file)
        cfg = relays.get(name)
        if not isinstance(cfg, dict) or not cfg.get("url"):
            break

        cmd = _build_relay_ffmpeg_cmd(
            ffmpeg_bin,
            str(cfg.get("stream", "cam1")),
            str(cfg["url"]),
            audio_copy=bool(cfg.get("audio_copy", False)),
        )

        launch_ts = time.monotonic()
        _update_relay_state(name, relays_file, status="streaming", restarts=restarts, last_error=None)

        with open_private_log(log_file) as lf:
            lf.write(f"\n[trilby-relay] {time.strftime('%Y-%m-%d %H:%M:%S')} starting ffmpeg (attempt #{restarts + 1})\n".encode("utf-8"))
            lf.flush()
            child_proc = subprocess.Popen(cmd, stdout=lf, stderr=lf)
            while not stop_requested and child_proc.poll() is None:
                time.sleep(0.25)

            if stop_requested and child_proc.poll() is None:
                with contextlib.suppress(OSError):
                    child_proc.terminate()
                try:
                    child_proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    with contextlib.suppress(OSError):
                        child_proc.kill()
                    child_proc.wait()
                lf.write(f"[trilby-relay] {time.strftime('%Y-%m-%d %H:%M:%S')} stopped cleanly.\n".encode("utf-8"))
                break

            rc = child_proc.returncode
            alive_sec = time.monotonic() - launch_ts
            if alive_sec >= _STABLE_RESET_SEC:
                backoff_idx = 0
            delay = _BACKOFF_STEPS[min(backoff_idx, len(_BACKOFF_STEPS) - 1)]
            backoff_idx = min(backoff_idx + 1, len(_BACKOFF_STEPS) - 1)
            restarts += 1
            msg = f"ffmpeg exited (code {rc}); reconnecting in {delay}s"
            lf.write(f"[trilby-relay] {time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n".encode("utf-8"))

        _update_relay_state(name, relays_file, status="reconnecting", restarts=restarts, last_error=msg)

        slept = 0.0
        while not stop_requested and slept < delay:
            time.sleep(0.25)
            slept += 0.25

    _update_relay_state(name, relays_file, status="stopped", restarts=restarts, last_error=None, clear_pid=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        return 1
    name = args[0]
    relays_file = Path(args[1]) if len(args) > 1 and args[1] else None
    return run_supervisor(name, relays_file=relays_file)


if __name__ == "__main__":
    raise SystemExit(main())
