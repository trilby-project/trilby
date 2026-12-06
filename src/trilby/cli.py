"""CLI entry point for Trilby."""

from __future__ import annotations

import argparse
import json
import sys

from trilby import __version__
from trilby.doctor import CheckResult, run_doctor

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

    print(f"{bold}Trilby Doctor v{__version__}{reset} — Diagnóstico de producción audiovisual")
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

    doc_parser = subparsers.add_parser(
        "doctor",
        help="Audita el sistema (solo lectura) para producción audiovisual y broadcast.",
    )
    doc_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Imprime el diagnóstico en formato JSON estructurado.",
    )

    args = parser.parse_args(argv)

    if args.command == "doctor":
        results = run_doctor()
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

    return 0
