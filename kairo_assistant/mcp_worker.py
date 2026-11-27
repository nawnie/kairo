"""Single-request MCP SDK worker, run under the SDK-owning Python environment."""

from __future__ import annotations

import asyncio
from hashlib import sha256
import importlib.metadata
import json
import math
import os
import re
import sys
import time
from typing import Any


MAX_REQUEST_BYTES = 1_000_000


class CallDeadlineExceededBeforeInvocation(TimeoutError):
    """The step deadline expired before the requested tool action began."""


async def _await_before_deadline(awaitable: Any, *, timeout_seconds: float,
                                 deadline_monotonic: float | None) -> Any:
    if deadline_monotonic is None:
        return await awaitable
    remaining = deadline_monotonic - time.monotonic()
    if remaining <= 0:
        raise CallDeadlineExceededBeforeInvocation
    try:
        return await asyncio.wait_for(awaitable, timeout=min(timeout_seconds, remaining))
    except asyncio.TimeoutError as exc:
        if time.monotonic() >= deadline_monotonic:
            raise CallDeadlineExceededBeforeInvocation from exc
        raise


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _jsonable(value: Any) -> Any:
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump(mode="json", by_alias=True, exclude_none=True)
    raise TypeError("MCP SDK result has no JSON-safe model_dump")


async def _invoke(request: dict[str, Any]) -> dict[str, Any]:
    # Import only in the selected SDK environment; Kairo's default Python stays dependency-free.
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server = request.get("server")
    operation = request.get("operation")
    if not isinstance(server, dict) or not isinstance(operation, dict):
        raise ValueError("worker request is missing server or operation")
    request_id = request.get("request_id")
    if (not isinstance(request_id, str) or len(request_id) > 128
            or re.fullmatch(r"[A-Za-z0-9_.:-]+", request_id) is None
            or operation.get("request_id") != request_id):
        raise ValueError("worker request id is missing, malformed, or unbound")
    if request.get("schema") != "kairo.mcp-sdk-worker.request.v1":
        raise ValueError("unsupported worker request schema")
    timeout_seconds = float(request.get("timeout_seconds", 30))
    if not 0 < timeout_seconds <= 120:
        raise ValueError("worker timeout is outside the configured bound")
    deadline_value = request.get("deadline_monotonic")
    if (deadline_value is not None
            and (type(deadline_value) not in {int, float}
                 or not math.isfinite(deadline_value))):
        raise ValueError("worker deadline must be a finite monotonic timestamp")
    deadline_monotonic = float(deadline_value) if deadline_value is not None else None
    if (deadline_monotonic is not None
            and deadline_monotonic <= time.monotonic()):
        raise CallDeadlineExceededBeforeInvocation
    command = server.get("command")
    args = server.get("args", [])
    env = server.get("env", {})
    cwd = server.get("cwd")
    if not isinstance(command, str) or not os.path.isabs(command):
        raise ValueError("server command must be an absolute path")
    if not isinstance(args, list) or any(not isinstance(arg, str) for arg in args):
        raise ValueError("server args must be a list of strings")
    if not isinstance(env, dict) or any(not isinstance(k, str) or not isinstance(v, str)
                                        for k, v in env.items()):
        raise ValueError("server env must contain string keys and values")
    if cwd is not None and (not isinstance(cwd, str) or not os.path.isabs(cwd)):
        raise ValueError("server cwd must be an absolute path")

    sdk_version = importlib.metadata.version("mcp")
    if sdk_version != request.get("expected_sdk_version"):
        raise ValueError("unexpected MCP SDK version")
    parameters = StdioServerParameters(command=command, args=args, env=env, cwd=cwd)
    with open(os.devnull, "w", encoding="utf-8") as errlog:
        async with Client(stdio_client(parameters, errlog=errlog), mode="auto") as client:
            if operation.get("operation") == "list_tools":
                result = await _await_before_deadline(
                    client.list_tools(), timeout_seconds=timeout_seconds,
                    deadline_monotonic=deadline_monotonic)
            elif operation.get("operation") == "call_tool":
                name = operation.get("tool_name")
                arguments = operation.get("arguments")
                if not isinstance(name, str) or not isinstance(arguments, dict):
                    raise ValueError("call_tool requires a tool name and argument object")
                result = await client.call_tool(name, arguments,
                                                read_timeout_seconds=timeout_seconds)
            elif operation.get("operation") == "call_tool_checked":
                name = operation.get("tool_name")
                arguments = operation.get("arguments")
                expected_schema = operation.get("expected_tool_schema_sha256")
                if (not isinstance(name, str) or not isinstance(arguments, dict)
                        or not isinstance(expected_schema, str)
                        or re.fullmatch(r"[0-9a-f]{64}", expected_schema) is None):
                    raise ValueError("checked call requires a tool, arguments, and schema hash")
                catalog = _jsonable(await _await_before_deadline(
                    client.list_tools(), timeout_seconds=timeout_seconds,
                    deadline_monotonic=deadline_monotonic))
                descriptors = catalog.get("tools") if isinstance(catalog, dict) else None
                if not isinstance(descriptors, list) or any(
                        not isinstance(item, dict) for item in descriptors):
                    raise ValueError("MCP server returned a malformed tools catalog")
                matches = [item for item in descriptors if item.get("name") == name]
                if len(matches) != 1:
                    raise PermissionError("MCP server did not expose exactly one matching tool")
                observed_schema = sha256(_canonical(matches[0])).hexdigest()
                if observed_schema != expected_schema:
                    raise PermissionError("MCP tool schema changed after Kairo authorization")
                if deadline_monotonic is not None:
                    remaining = deadline_monotonic - time.monotonic()
                    if remaining <= 0:
                        raise CallDeadlineExceededBeforeInvocation
                    timeout_seconds = min(timeout_seconds, remaining)
                tool_result = await client.call_tool(
                    name, arguments, read_timeout_seconds=timeout_seconds)
                result = {"observed_tool_schema_sha256": observed_schema,
                          "tool_result": _jsonable(tool_result)}
            else:
                raise ValueError("unsupported worker operation")

    response = {"schema": "kairo.mcp-sdk-worker.response.v1", "ok": True,
                "sdk_version": sdk_version, "result_request": request_id,
                "result": (result if operation.get("operation") == "call_tool_checked"
                           else _jsonable(result))}
    encoded = json.dumps(response, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    max_bytes = int(request.get("max_response_bytes", 1_000_000))
    if len(encoded.encode("utf-8")) > max_bytes:
        raise ValueError("MCP SDK result exceeds the configured response limit")
    return response


def main() -> int:
    line = sys.stdin.buffer.readline(MAX_REQUEST_BYTES + 1)
    request_id: str | None = None
    if not line or len(line) > MAX_REQUEST_BYTES or not line.endswith(b"\n"):
        response = {"schema": "kairo.mcp-sdk-worker.response.v1", "ok": False,
                    "sdk_version": importlib.metadata.version("mcp"),
                    "error_type": "InvalidRequest"}
    else:
        try:
            request = json.loads(line.decode("utf-8"))
            if (not isinstance(request, dict)
                    or request.get("schema") != "kairo.mcp-sdk-worker.request.v1"):
                raise ValueError("invalid request schema")
            candidate_id = request.get("request_id")
            if (isinstance(candidate_id, str) and len(candidate_id) <= 128
                    and re.fullmatch(r"[A-Za-z0-9_.:-]+", candidate_id)):
                request_id = candidate_id
            response = asyncio.run(_invoke(request))
        except Exception as exc:
            try:
                version = importlib.metadata.version("mcp")
            except importlib.metadata.PackageNotFoundError:
                version = "unavailable"
            response = {"schema": "kairo.mcp-sdk-worker.response.v1", "ok": False,
                        "sdk_version": version, "result_request": request_id,
                        "error_type": type(exc).__name__}
    payload = json.dumps(response, ensure_ascii=False, separators=(",", ":"),
                         allow_nan=False).encode("utf-8") + b"\n"
    sys.stdout.buffer.write(payload)
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
