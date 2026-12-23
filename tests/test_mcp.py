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
    "trilby_hub_markers",
    "trilby_hub_usb",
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


def test_mcp_tools_list_exposes_all_13_tools() -> None:
    resp = _handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert resp is not None
    tools = resp["result"]["tools"]
    assert len(tools) == len(TOOLS) == 13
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
    assert len(responses[2]["result"]["tools"]) == 13


def test_mcp_hub_markers_and_usb_tools(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    import trilby.hub.markers as markers_mod

    markers_file = tmp_path / "markers.json"
    monkeypatch.setattr(markers_mod, "MARKERS_FILE", markers_file)

    # Add marker via MCP (tests tuple unpacking of hub_add_marker)
    add_resp = _handle_request({
        "jsonrpc": "2.0",
        "id": 10,
        "method": "tools/call",
        "params": {
            "name": "trilby_hub_markers",
            "arguments": {"action": "add", "stream": "cam1", "label": "MCP Note", "pre_roll": 10, "duration": 20},
        },
    })
    assert add_resp is not None and add_resp["result"]["isError"] is False
    added = json.loads(add_resp["result"]["content"][0]["text"])
    assert added["stream"] == "cam1" and added["label"] == "MCP Note"

    # List markers via MCP
    list_resp = _handle_request({
        "jsonrpc": "2.0",
        "id": 11,
        "method": "tools/call",
        "params": {"name": "trilby_hub_markers", "arguments": {"action": "list", "stream": "cam1"}},
    })
    assert list_resp is not None and list_resp["result"]["isError"] is False
    listed = json.loads(list_resp["result"]["content"][0]["text"])
    assert len(listed) == 1 and listed[0]["id"] == added["id"]

    # Remove marker via MCP
    rm_resp = _handle_request({
        "jsonrpc": "2.0",
        "id": 12,
        "method": "tools/call",
        "params": {"name": "trilby_hub_markers", "arguments": {"action": "remove", "marker_id": added["id"]}},
    })
    assert rm_resp is not None and rm_resp["result"]["isError"] is False

    # List USB via MCP
    usb_resp = _handle_request({
        "jsonrpc": "2.0",
        "id": 13,
        "method": "tools/call",
        "params": {"name": "trilby_hub_usb", "arguments": {"action": "list"}},
    })
    assert usb_resp is not None and usb_resp["result"]["isError"] is False
    usb_payload = json.loads(usb_resp["result"]["content"][0]["text"])
    assert "detected" in usb_payload and "sources" in usb_payload

    # Invalid enum on trilby_hub_usb -> -32602
    bad_usb = _handle_request({
        "jsonrpc": "2.0",
        "id": 14,
        "method": "tools/call",
        "params": {"name": "trilby_hub_usb", "arguments": {"action": "bogus"}},
    })
    assert bad_usb is not None and bad_usb["error"]["code"] == -32602
