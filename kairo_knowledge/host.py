"""Host-injected, project-scoped construction for the read-only Pi wiki lane.

This module does not connect to Shawn Core or the Pi itself. The owning host
must inject its already-authorized ``McpToolCaller`` and trusted project grant.
"""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
from pathlib import Path, PureWindowsPath
from typing import Any

from kairo_assistant.mcp_gateway import McpServerSpec, McpToolBroker
from kairo_assistant.mcp_decision import KairoDecisionReceiptVerifier

from .feedback import SQLiteFeedbackLedger
from .reader import McpToolCaller, PiMcpReaderClient, PiReadOnlyAdapter
from .runner import KairoKnowledgeRunner


_TOOL_ARGUMENTS = {
    "pi_relay_status": frozenset(),
    "pi_relay_search": frozenset({"project_id", "query", "limit"}),
    "pi_relay_source": frozenset({"project_id", "source_id"}),
}

_KAIRO_READER_TOOLS = frozenset({"pi_relay_search", "pi_relay_source"})
_ORIGIN_CONFIG_ENV = frozenset({
    "AES_PI_RELAY_CONFIG_PATH",
    "AES_PI_RELAY_CONFIG_SHA256",
    "AES_PI_RELAY_CONFIG_CLIENT_SID",
    "AES_PI_RELAY_ADAPTER_SHA256",
})


def _valid_origin_binding(env: Mapping[str, str]) -> bool:
    import re
    from pathlib import PureWindowsPath

    raw_path = env.get("AES_PI_RELAY_CONFIG_PATH")
    digest = env.get("AES_PI_RELAY_CONFIG_SHA256")
    client_sid = env.get("AES_PI_RELAY_CONFIG_CLIENT_SID")
    adapter_sha256 = env.get("AES_PI_RELAY_ADAPTER_SHA256")
    if (not isinstance(raw_path, str) or not isinstance(digest, str)
            or not isinstance(client_sid, str) or not isinstance(adapter_sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            or re.fullmatch(r"[0-9a-f]{64}", adapter_sha256) is None
            or re.fullmatch(r"S-1-(?:[0-9]+-){1,14}[0-9]+", client_sid) is None):
        return False
    path = PureWindowsPath(raw_path)
    root = PureWindowsPath(r"C:\ProgramData\AESPiRelay\clients")
    return (path.is_absolute() and path.drive.casefold() == root.drive.casefold()
            and len(path.parts) == len(root.parts) + 2
            and tuple(part.casefold() for part in path.parts[:len(root.parts)])
            == tuple(part.casefold() for part in root.parts)
            and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", path.parts[-2]) is not None
            and path.name.casefold() == "client.json")


def build_kairo_pi_reader_server_spec(
    *,
    command,
    helper_python,
    adapter_script,
    cwd,
    expected_sdk_version: str,
    config_path: str,
    config_sha256: str,
    client_sid: str,
    adapter_script_sha256: str,
) -> McpServerSpec:
    """Bind the reader adapter to a reviewed, per-origin config selection.

    Runtime executables and SDK version must be observed by the enrolling host
    and supplied explicitly. This factory never searches PATH or the registry.
    """
    import re
    if not re.fullmatch(r"[0-9a-f]{64}", config_sha256):
        raise ValueError("origin config digest must be lowercase SHA-256")
    if not re.fullmatch(r"[0-9a-f]{64}", adapter_script_sha256):
        raise ValueError("adapter script digest must be lowercase SHA-256")
    if not re.fullmatch(r"S-1-(?:[0-9]+-){1,14}[0-9]+", client_sid):
        raise ValueError("origin client SID must be a canonical SID string")
    script = Path(adapter_script)
    if not script.is_absolute() or not script.is_file():
        raise FileNotFoundError("adapter script must be an observed absolute file")
    if hashlib.sha256(script.read_bytes()).hexdigest() != adapter_script_sha256:
        raise ValueError("adapter script bytes do not match the reviewed digest")
    selected = PureWindowsPath(config_path)
    root = PureWindowsPath(r"C:\ProgramData\AESPiRelay\clients")
    if (not selected.is_absolute() or selected.drive.casefold() != root.drive.casefold()
            or len(selected.parts) != len(root.parts) + 2
            or tuple(part.casefold() for part in selected.parts[:len(root.parts)])
            != tuple(part.casefold() for part in root.parts)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", selected.parts[-2])
            or selected.name.casefold() != "client.json"):
        raise ValueError("origin config path must select one fixed ProgramData client subtree")
    return McpServerSpec(
        server_id="kairo_pi_reader",
        command=Path(command),
        helper_python=Path(helper_python),
        args=("-I", "-B", str(script)),
        env={
            "AES_PI_RELAY_CONFIG_PATH": str(selected),
            "AES_PI_RELAY_CONFIG_SHA256": config_sha256,
            "AES_PI_RELAY_CONFIG_CLIENT_SID": client_sid,
            "AES_PI_RELAY_ADAPTER_SHA256": adapter_script_sha256,
        },
        cwd=Path(cwd),
        expected_sdk_version=expected_sdk_version,
    )


def build_kairo_pi_reader_broker(
    server: McpServerSpec,
    *,
    decision_receipt_verifier: KairoDecisionReceiptVerifier,
    active_goal_hash_provider,
    active_observation_hash_provider,
) -> McpToolBroker:
    """Construct the fixed two-read Kairo broker; no legacy/unscoped calls."""
    if server.server_id != "kairo_pi_reader":
        raise ValueError("reader server id must be kairo_pi_reader")
    if (set(server.env) != _ORIGIN_CONFIG_ENV or not _valid_origin_binding(server.env)
            or len(server.args) != 3 or server.args[:2] != ("-I", "-B")
            or not Path(server.args[2]).is_absolute()
            or not Path(server.args[2]).is_file()):
        raise ValueError("reader server must use the adapter and a valid complete per-origin binding")
    if not callable(getattr(decision_receipt_verifier, "verify", None)):
        raise ValueError("a configured Kairo-S receipt verifier is required")
    if not callable(active_goal_hash_provider) or not callable(active_observation_hash_provider):
        raise ValueError("active goal and observation hash providers are required")
    return McpToolBroker(
        server,
        allowed_tools=_KAIRO_READER_TOOLS,
        legacy_transport_tools=frozenset(),
        max_calls=2,
        timeout_seconds=20.0,
        max_response_bytes=256 * 1024,
        decision_receipt_verifier=decision_receipt_verifier,
        active_goal_hash_provider=active_goal_hash_provider,
        active_observation_hash_provider=active_observation_hash_provider,
    )


class HostPiToolCaller:
    """Restrict a host-owned MCP caller to Pi read tools and explicit projects.

    The wrapped caller must already enforce the host's active task and Core
    grants. This wrapper neither creates credentials nor issues Kairo permits.
    """

    def __init__(self, caller: McpToolCaller, *, authorized_project_ids: frozenset[str]):
        if not callable(getattr(caller, "call_tool", None)):
            raise TypeError("caller must provide the host-owned call_tool method")
        if not isinstance(authorized_project_ids, frozenset) or not authorized_project_ids:
            raise ValueError("a non-empty immutable trusted project grant is required")
        self._caller = caller
        self._authorized_project_ids = authorized_project_ids

    def call_tool(self, name: str, arguments: Mapping[str, object]) -> Mapping[str, Any]:
        expected = _TOOL_ARGUMENTS.get(name)
        if expected is None:
            raise PermissionError("tool is outside the fixed Pi read allowlist")
        if not isinstance(arguments, Mapping) or set(arguments) != expected:
            raise ValueError("Pi tool arguments do not match the fixed read schema")
        if name == "pi_relay_status":
            return self._caller.call_tool(name, {})

        project_id = arguments.get("project_id")
        if not isinstance(project_id, str) or project_id not in self._authorized_project_ids:
            raise PermissionError("project is outside the trusted host grant")
        if name == "pi_relay_search":
            query = arguments.get("query")
            limit = arguments.get("limit")
            if not isinstance(query, str) or not query.strip() or len(query) > 1000:
                raise ValueError("search query must contain 1-1000 characters")
            if type(limit) is not int or not 1 <= limit <= 10:
                raise ValueError("search limit must be an integer from 1 to 10")
        return self._caller.call_tool(name, dict(arguments))


def build_host_pi_knowledge_runner(
    caller: McpToolCaller,
    *,
    authorized_project_ids: frozenset[str],
    feedback_ledger: SQLiteFeedbackLedger | None = None,
) -> KairoKnowledgeRunner:
    """Compose Kairo's bounded reader from a host caller and trusted grant.

    ``feedback_ledger`` defaults to ``None``. Callers must not construct or
    weaken the grant from retrieved content or model-proposed project IDs.
    """
    scoped_caller = HostPiToolCaller(
        caller,
        authorized_project_ids=authorized_project_ids,
    )
    reader = PiReadOnlyAdapter(
        PiMcpReaderClient(scoped_caller),
        authorized_project_ids=authorized_project_ids,
    )
    return KairoKnowledgeRunner(reader, feedback_ledger=feedback_ledger)
