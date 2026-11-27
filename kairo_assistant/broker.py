"""Fail-closed tool broker for bounded assistant actions."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
from typing import Callable, Any, TYPE_CHECKING

if TYPE_CHECKING:
    from .mcp_gateway import McpToolBroker, McpToolPermit


@dataclass(frozen=True)
class ToolRequest:
    request_id: str
    tool: str
    path: str | None = None
    arguments: dict[str, Any] | None = None
    authorization: McpToolPermit | None = None
    skill_contract_sha256: str | None = None
    skill_step_id: str | None = None
    goal_skill_binding_sha256: str | None = None
    skill_run_id: str | None = None


class ToolBroker:
    def __init__(self, root: Path, *, max_requests: int = 8) -> None:
        self.root = root.resolve()
        self.max_requests = max_requests
        self.used = 0
        self._request_ids: set[str] = set()
        self._tools: dict[str, Callable[[ToolRequest], Any]] = {
            "read_file": self._read_file,
        }

    def register_mcp(self, server_id: str, broker: McpToolBroker) -> None:
        """Register one MCP bridge behind this broker's request budget and IDs."""
        if not server_id or broker.server.server_id != server_id:
            raise ValueError("MCP registration must match the configured server id")
        tool = f"mcp:{server_id}"
        if tool in self._tools:
            raise ValueError("MCP server is already registered")
        self._tools[tool] = lambda request: self._execute_mcp(broker, request)

    @staticmethod
    def _execute_mcp(broker: McpToolBroker, request: ToolRequest) -> Any:
        permit = request.authorization
        if permit is None:
            raise PermissionError("MCP tool request requires a Kairo permit")
        if request.request_id != permit.request_id:
            raise PermissionError("Kairo request id does not match the MCP permit")
        if request.arguments is None:
            raise ValueError("MCP tool request requires an argument object")
        request_skill_fields = (
            request.skill_run_id, request.skill_contract_sha256,
            request.skill_step_id, request.goal_skill_binding_sha256)
        if any(value is not None for value in request_skill_fields) and not all(
                isinstance(value, str) and value for value in request_skill_fields):
            raise ValueError("skill context requires run id, contract hash, step id, and binding hash")
        permit_skill_fields = (
            permit.skill_run_id, permit.skill_contract_sha256, permit.skill_step_id,
            permit.tool_schema_sha256, permit.decision_receipt_sha256,
            permit.skill_goal_sha256, permit.goal_skill_binding_sha256,
            permit.skill_observation_sha256)
        permit_is_skill_bound = any(value is not None for value in permit_skill_fields)
        if permit_is_skill_bound != all(
                isinstance(value, str) and value for value in permit_skill_fields):
            raise PermissionError("MCP permit has an incomplete skill binding")
        if permit_is_skill_bound:
            deadline = permit.execution_deadline_monotonic
            if type(deadline) not in {int, float} or not math.isfinite(deadline):
                raise PermissionError("skill permit has no valid execution deadline")
            permit_skill_context = (
                permit.skill_run_id, permit.skill_contract_sha256,
                permit.skill_step_id, permit.goal_skill_binding_sha256)
            if request_skill_fields != permit_skill_context:
                raise PermissionError("request skill context does not match the MCP permit")
        else:
            if permit.execution_deadline_monotonic is not None:
                raise PermissionError("raw MCP permit must not carry a skill deadline")
            if any(value is not None for value in request_skill_fields):
                raise PermissionError("skill-tagged request requires a Kairo-S-authorized permit")
        return broker.execute_call(permit, request.arguments)

    def execute(self, request: ToolRequest) -> Any:
        if not request.request_id:
            raise ValueError("request_id is required")
        if request.request_id in self._request_ids:
            raise ValueError("request_id must be unique")
        if self.used >= self.max_requests:
            raise PermissionError("tool budget exhausted")
        handler = self._tools.get(request.tool)
        if handler is None:
            raise PermissionError("tool is not allowlisted")
        self.used += 1
        self._request_ids.add(request.request_id)
        return handler(request)

    def _read_file(self, request: ToolRequest) -> str:
        if not request.path:
            raise ValueError("path is required")
        raw_target = Path(os.path.abspath(request.path))
        current = self.root
        try:
            raw_relative = raw_target.relative_to(self.root)
        except ValueError as exc:
            raise PermissionError("path is outside broker root") from exc
        for part in raw_relative.parts:
            current = current / part
            if current.is_symlink():
                raise PermissionError("reparse-point paths are not allowed")
        target = raw_target.resolve()
        try:
            target.relative_to(self.root)
        except ValueError as exc:
            raise PermissionError("path is outside broker root") from exc
        if not target.is_file():
            raise FileNotFoundError(str(target))
        return target.read_text(encoding="utf-8")
