import json
import os
from pathlib import Path
import sys

import pytest

from kairo_assistant import McpServerSpec, McpToolBroker, ToolBroker, ToolRequest


MCP_PYTHON = Path(os.environ.get(
    "KAIRO_MCP_SDK_PYTHON",
    r"C:\Users\Shawn\AppData\Local\AIWF\comfy-mcp\venv\Scripts\python.exe"))


LEGACY_SERVER = r'''import json, sys
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    request_id = message.get("id")
    if method == "server/discover":
        response = {"jsonrpc": "2.0", "id": request_id,
                    "error": {"code": -32601, "message": "Method not found"}}
    elif method == "initialize":
        version = message["params"]["protocolVersion"]
        response = {"jsonrpc": "2.0", "id": request_id, "result": {
            "protocolVersion": version, "capabilities": {"tools": {}},
            "serverInfo": {"name": "fixture", "version": "1.0"}}}
    elif method == "notifications/initialized":
        continue
    elif method == "tools/list":
        response = {"jsonrpc": "2.0", "id": request_id, "result": {
            "tools": [{"name": "fixture.echo", "description": "fixture – only",
                       "inputSchema": {"type": "object", "properties": {
                           "value": {"type": "string"}}, "required": ["value"]}}]}}
    elif method == "tools/call":
        value = message["params"]["arguments"]["value"]
        response = {"jsonrpc": "2.0", "id": request_id, "result": {
            "content": [{"type": "text", "text": value}], "isError": False}}
    else:
        response = {"jsonrpc": "2.0", "id": request_id,
                    "error": {"code": -32601, "message": "Method not found"}}
    sys.stdout.write(json.dumps(response) + "\n")
    sys.stdout.flush()
'''


def _broker(tmp_path: Path, *, allowed_tools=frozenset({"fixture.echo"}), max_calls=1):
    if not MCP_PYTHON.is_file():
        pytest.skip("installed MCP SDK runtime is unavailable on this workstation")
    server_script = tmp_path / "fixture_mcp_server.py"
    server_script.write_text(LEGACY_SERVER, encoding="utf-8")
    server = McpServerSpec("fixture", Path(sys.executable).resolve(), MCP_PYTHON.resolve(),
                           args=("-u", str(server_script)), cwd=tmp_path.resolve(), env={})
    return McpToolBroker(server, allowed_tools=frozenset(allowed_tools),
                         legacy_transport_tools=frozenset(allowed_tools), max_calls=max_calls,
                         permit_ttl_seconds=20, timeout_seconds=10)


def test_sdk_lists_legacy_stdio_tools_and_executes_one_kairo_permitted_call(tmp_path: Path):
    broker = _broker(tmp_path)
    catalog = broker.list_tools()
    assert [tool["name"] for tool in catalog] == ["fixture.echo"]

    arguments = {"value": "kairo-owned"}
    permit = broker.authorize_call("fixture-call-1", "fixture.echo", arguments)
    result = broker.execute_call(permit, arguments)
    assert result["verified"] is False
    assert result["result"]["content"][0]["text"] == "kairo-owned"

    with pytest.raises(PermissionError, match="already been consumed"):
        broker.execute_call(permit, arguments)


def test_mcp_policy_denies_tools_before_starting_the_server(tmp_path: Path):
    broker = _broker(tmp_path, allowed_tools=frozenset(), max_calls=1)
    with pytest.raises(PermissionError, match="not allowlisted"):
        broker.authorize_call("denied-call", "fixture.echo", {"value": "x"})


def test_mcp_permit_binds_exact_arguments_and_expiry(tmp_path: Path):
    broker = _broker(tmp_path)
    args = {"value": "one"}
    permit = broker.authorize_call("bound-call", "fixture.echo", args, now=10)
    with pytest.raises(PermissionError, match="arguments differ"):
        broker.execute_call(permit, {"value": "two"}, now=11)
    with pytest.raises(PermissionError, match="expired"):
        broker.execute_call(permit, args, now=31)


def test_mcp_request_ids_and_call_budget_are_unique(tmp_path: Path):
    broker = _broker(tmp_path, max_calls=1)
    args = {"value": "one"}
    broker.authorize_call("first", "fixture.echo", args)
    with pytest.raises(ValueError, match="unique"):
        broker.authorize_call("first", "fixture.echo", args)
    with pytest.raises(PermissionError, match="budget exhausted"):
        broker.authorize_call("second", "fixture.echo", args)


def test_existing_kairo_tool_broker_requires_matching_mcp_permit(tmp_path: Path):
    mcp_broker = _broker(tmp_path)
    kairo_broker = ToolBroker(tmp_path, max_requests=3)
    kairo_broker.register_mcp("fixture", mcp_broker)
    args = {"value": "central-broker"}
    permit = mcp_broker.authorize_call("central-request", "fixture.echo", args)

    with pytest.raises(PermissionError, match="requires a Kairo permit"):
        kairo_broker.execute(ToolRequest("missing-permit", "mcp:fixture", arguments=args))
    with pytest.raises(PermissionError, match="does not match"):
        kairo_broker.execute(ToolRequest("wrong-id", "mcp:fixture", arguments=args,
                                         authorization=permit))

    result = kairo_broker.execute(ToolRequest("central-request", "mcp:fixture",
                                               arguments=args, authorization=permit))
    assert result["verified"] is False
    assert result["request_id"] == permit.request_id
    assert result["result"]["content"][0]["text"] == "central-broker"
