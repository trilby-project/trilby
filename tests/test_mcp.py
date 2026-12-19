"""Tests for the zero-dependency JSON-RPC 2.0 MCP server (`trilby mcp`)."""

from __future__ import annotations

import io
import json
import pytest

from trilby import __version__
from trilby.mcp import PROTOCOL_VERSION, TOOLS, _handle_request, serve_stdio

EXPECTED_TOOLS = {
    "trilby_check",
    "trilby_transcribe",
    "trilby_audio",
    "trilby_extract",
    "trilby_mic_status",
    "trilby_hub_status",
    "trilby_hub_record",
    "trilby_hub_add_camera",
    "trilby_hub_remove_camera",
    "trilby_hub_relay",
    "trilby_clip",
}


def test_mcp_initialize_ping_and_notification() -> None:
    init_resp = _handle_request({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": PROTOCOL_VERSION},
    })
    assert init_resp is not None
    assert init_resp["id"] == 1
    assert init_resp["result"]["serverInfo"] == {"name": "trilby", "version": __version__}
    assert init_resp["result"]["protocolVersion"] == PROTOCOL_VERSION

    assert _handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    ping_resp = _handle_request({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert ping_resp == {"jsonrpc": "2.0", "id": 2, "result": {}}


def test_mcp_tools_list_exposes_all_11_tools() -> None:
    resp = _handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert resp is not None
    tools = resp["result"]["tools"]
    assert len(tools) == len(TOOLS) == 11
    names = {t["name"] for t in tools}
    assert names == EXPECTED_TOOLS
    for tool in tools:
        assert "description" in tool and tool["description"]
        assert tool["inputSchema"]["type"] == "object"


def test_mcp_unknown_tool_and_method_errors() -> None:
    unknown_tool = _handle_request({
        "jsonrpc": "2.0",
        "id": 4,
        "method": "tools/call",
        "params": {"name": "trilby_nonexistent", "arguments": {}},
    })
    assert unknown_tool is not None
    assert unknown_tool["result"]["isError"] is True

    missing_param = _handle_request({
        "jsonrpc": "2.0",
        "id": 5,
        "method": "tools/call",
        "params": {"name": "trilby_clip", "arguments": {}},
    })
    assert missing_param is not None
    assert missing_param["error"]["code"] == -32602

    unknown_method = _handle_request({
        "jsonrpc": "2.0",
        "id": 6,
        "method": "does/not/exist",
    })
    assert unknown_method is not None
    assert unknown_method["error"]["code"] == -32601


def test_mcp_serve_stdio_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
        "{invalid json",
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
    ]) + "\n"
    fake_in = io.StringIO(lines)
    fake_out = io.StringIO()
    monkeypatch.setattr("sys.stdin", fake_in)
    monkeypatch.setattr("sys.stdout", fake_out)

    rc = serve_stdio()
    assert rc == 0

    responses = [json.loads(line) for line in fake_out.getvalue().splitlines() if line.strip()]
    assert len(responses) == 3
    assert responses[0] == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert responses[1]["error"]["code"] == -32700
    assert responses[2]["id"] == 2
    assert len(responses[2]["result"]["tools"]) == 11
