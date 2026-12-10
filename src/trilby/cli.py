"""CLI entry point for Trilby."""

from __future__ import annotations

import argparse
import json
import sys

from trilby import __version__
from trilby.audio import install_audio_env, run_audio
from trilby.check import CheckResult, run_check
from trilby.transcribe import install_transcribe_env, run_transcribe

_COLORS = {
    "OK": "\033[32m",
    "WARN": "\033[33m",
    "FAIL": "\033[31m",
    "INFO": "\033[36m",
    "RESET": "\033[0m",
    "BOLD": "\033[1m",
    "DIM": "\033[2m",
}

_BADGES = {
    "OK": "[ OK ]",
    "WARN": "[WARN]",
    "FAIL": "[FAIL]",
    "INFO": "[INFO]",
}


def _use_color() -> bool:
    return sys.stdout.isatty()


def _print_report(results: list[CheckResult]) -> None:
    color = _use_color()
    bold = _COLORS["BOLD"] if color else ""
    dim = _COLORS["DIM"] if color else ""
    reset = _COLORS["RESET"] if color else ""

    print(f"{bold}Trilby Check v{__version__}{reset} — Diagnóstico de producción audiovisual")
    print("=" * 68)

    current_cat = None
    counts = {"OK": 0, "WARN": 0, "FAIL": 0, "INFO": 0}

    for item in results:
        counts[item.status] += 1
        if item.category != current_cat:
            current_cat = item.category
            print(f"\n{bold}{current_cat}{reset}")

        c = _COLORS[item.status] if color else ""
        badge = _BADGES[item.status]
        print(f"  {c}{badge}{reset} {bold}{item.name}:{reset} {item.detail}")
        if item.fix:
            print(f"         {dim}→ {item.fix}{reset}")

    print("\n" + "=" * 68)
    print(
        f"Resumen: {counts['OK']} OK · {counts['WARN']} WARN · "
        f"{counts['FAIL']} FAIL · {counts['INFO']} INFO"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="trilby",
        description="Trilby — Ingeniería abierta para la producción audiovisual.",
    )
    parser.add_argument(
        "--version", action="version", version=f"trilby {__version__}"
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # trilby check
    check_parser = subparsers.add_parser(
        "check",
        help="Audita el sistema (solo lectura) para producción audiovisual y broadcast.",
    )
    check_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Imprime el diagnóstico en formato JSON estructurado.",
    )

    # trilby transcribe
    tr_parser = subparsers.add_parser(
        "transcribe",
        help="Transcribe audio/video localmente con timestamps exactos por palabra (faster-whisper).",
    )
    tr_parser.add_argument(
        "input",
        nargs="?",
        help="Ruta al archivo de audio o video",
    )
    tr_parser.add_argument(
        "--lang",
        default="es",
        help="Idioma (por defecto: es)",
    )
    tr_parser.add_argument(
        "--model",
        default="small",
        help="Modelo Whisper: tiny, base, small, medium, large-v3 (por defecto: small)",
    )
    tr_parser.add_argument(
        "--device",
        default="cpu",
        help="Dispositivo de inferencia: cpu, cuda, auto (por defecto: cpu)",
    )
    tr_parser.add_argument(
        "--compute-type",
        default="int8",
        dest="compute_type",
        help="Precisión de cómputo: int8, float16, float32 (por defecto: int8)",
    )
    tr_parser.add_argument(
        "--srt",
        help="Ruta opcional para guardar subtítulos estáticos .srt",
    )
    tr_parser.add_argument(
        "--json",
        dest="json_out",
        help="Ruta opcional para guardar JSON con timestamps por palabra",
    )
    tr_parser.add_argument(
        "--ass",
        help="Ruta opcional para guardar subtítulos animados con resaltado por palabra (.ass)",
    )
    tr_parser.add_argument(
        "--max-words",
        type=int,
        default=5,
        dest="max_words",
        help="Máximo de palabras por bloque en .ass (por defecto: 5)",
    )
    tr_parser.add_argument(
        "--burn",
        nargs="?",
        const="__AUTO__",
        default=None,
        metavar="VIDEO_SALIDA",
        help="Quema los subtítulos .ass en un nuevo MP4 en un solo paso (por defecto: <video>_subs.mp4)",
    )
    tr_parser.add_argument(
        "--install-env",
        action="store_true",
        help="Instala el entorno aislado de faster-whisper (uv + Python 3.12 + av<17)",
    )

    # trilby audio
    aud_parser = subparsers.add_parser(
        "audio",
        help="Limpia y restaura voz localmente: 'fast' (DeepFilterNet), 'studio' (resemble-enhance) o 'compare'.",
    )
    aud_parser.add_argument(
        "input",
        nargs="?",
        help="Ruta al archivo de audio o video",
    )
    aud_parser.add_argument(
        "--mode",
        choices=("fast", "studio", "compare"),
        default="fast",
        help="Perfil: 'fast' (DeepFilterNet, rápido en CPU), 'studio' (resemble-enhance, eco/sala) o 'compare' (genera original + ambos para A/B)",
    )
    aud_parser.add_argument(
        "-o",
        "--output",
        help="Ruta de salida opcional (por defecto: <archivo>_<mode>.mp3 o .mp4 con --keep-video)",
    )
    aud_parser.add_argument(
        "-s",
        "--start",
        help="Segundo de inicio para recortar un tramo (ej: 0 o 12.5)",
    )
    aud_parser.add_argument(
        "-t",
        "--duration",
        help="Duración en segundos del tramo a procesar (ej: 15)",
    )
    aud_parser.add_argument(
        "--nfe",
        type=int,
        default=16,
        help="Pasos de difusión para modo 'studio' / resemble-enhance (por defecto: 16)",
    )
    aud_parser.add_argument(
        "--keep-video",
        action="store_true",
        dest="keep_video",
        help="Si la entrada es video, devuelve un MP4 con el audio restaurado",
    )
    aud_parser.add_argument(
        "--no-radio",
        action="store_true",
        dest="no_radio",
        help="Omite la cadena de EQ/compresión/loudnorm (-16 LUFS) y deja la salida cruda del motor",
    )
    aud_parser.add_argument(
        "--install-env",
        choices=("fast", "studio", "all"),
        dest="install_audio_target",
        help="Instala el entorno aislado del motor: 'fast' (DeepFilterNet), 'studio' (resemble-enhance) o 'all'",
    )

    args = parser.parse_args(argv)

    if args.command == "check":
        results = run_check()
        if args.as_json:
            payload = {
                "version": __version__,
                "checks": [r.to_dict() for r in results],
            }
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            _print_report(results)

        has_fail = any(r.status == "FAIL" for r in results)
        return 1 if has_fail else 0

    if args.command == "transcribe":
        if args.install_env:
            return install_transcribe_env()
        if not args.input:
            tr_parser.error("Debés indicar un archivo de entrada o usar --install-env.")
        return run_transcribe(
            input_file=args.input,
            lang=args.lang,
            model=args.model,
            compute_type=args.compute_type,
            device=args.device,
            srt_path=args.srt,
            json_path=args.json_out,
            ass_path=args.ass,
            max_words=args.max_words,
            burn=args.burn,
        )

    if args.command == "audio":
        if args.install_audio_target:
            return install_audio_env(args.install_audio_target)
        if not args.input:
            aud_parser.error("Debés indicar un archivo de entrada o usar --install-env fast|studio|all.")
        return run_audio(
            input_file=args.input,
            mode=args.mode,
            output_path=args.output,
            start=args.start,
            duration=args.duration,
            nfe=args.nfe,
            keep_video=args.keep_video,
            apply_radio=not args.no_radio,
        )

    return 0
