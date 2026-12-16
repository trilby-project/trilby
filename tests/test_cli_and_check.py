"""Tests for CLI entry point and `trilby check` diagnostics."""

from __future__ import annotations

import json
import pytest

from trilby import __version__
from trilby.check import CheckResult, run_check
from trilby.cli import main

VALID_STATUSES = {"OK", "WARN", "FAIL", "INFO"}


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    captured = capsys.readouterr()
    assert f"trilby {__version__}" in captured.out


def test_cli_help_lists_all_subcommands(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for cmd in ("check", "transcribe", "audio", "extract", "mic", "mcp", "hub", "clip"):
        assert cmd in out


def test_run_check_structure() -> None:
    results = run_check()
    assert isinstance(results, list)
    assert len(results) > 0
    for item in results:
        assert isinstance(item, CheckResult)
        assert item.category
        assert item.name
        assert item.status in VALID_STATUSES
        assert isinstance(item.detail, str)


def test_cli_check_json_output(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["check", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["version"] == __version__
    assert isinstance(payload["checks"], list)
    assert len(payload["checks"]) > 0
    assert all(r["status"] in VALID_STATUSES for r in payload["checks"])
    expected_rc = 1 if any(r["status"] == "FAIL" for r in payload["checks"]) else 0
    assert rc == expected_rc
