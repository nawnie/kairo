"""Explicitly authorized, one-shot MCP calls through the installed MCP SDK."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import subprocess
from threading import Lock
import time
from types import MappingProxyType
from typing import Any, Callable, Literal, Mapping
from uuid import uuid4

from .mcp_decision import KairoDecisionReceipt, KairoDecisionReceiptVerifier
from .skill_contract import BranchStep, RepeatStep, SkillContract, ToolCallStep


WORKER = Path(__file__).with_name("mcp_worker.py")
MAX_REQUEST_BYTES = 1_000_000


class McpCallOutcomeUnknownError(RuntimeError):
    """The single-use permit crossed the MCP worker boundary without a result."""


class McpCallDeadlineExceededError(TimeoutError):
    """The skill deadline elapsed before the MCP tool call began."""


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _sha256_bytes(value: bytes) -> str:
    return sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _valid_id(value: str) -> bool:
    return bool(value) and len(value) <= 128 and re.fullmatch(r"[A-Za-z0-9_.:-]+", value) is not None


def _validate_sha256(value: str, label: str) -> None:
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError(f"{label} must be a lowercase SHA-256 digest")


def _find_tool_step(steps: tuple[Any, ...], step_id: str) -> ToolCallStep:
    matches: list[ToolCallStep] = []

    def visit(items: tuple[Any, ...]) -> None:
        for item in items:
            if isinstance(item, ToolCallStep):
                if item.step_id == step_id:
                    matches.append(item)
            elif isinstance(item, BranchStep):
                visit(item.when_true)
                visit(item.when_false)
            elif isinstance(item, RepeatStep):
                visit(item.body)

    visit(steps)
    if len(matches) != 1:
        raise PermissionError("skill step id must identify exactly one tool-call step")
    return matches[0]


@dataclass(frozen=True)
class McpServerSpec:
    server_id: str
    command: Path
    helper_python: Path
    args: tuple[str, ...] = ()
    env: Mapping[str, str] | None = None
    cwd: Path | None = None
    expected_sdk_version: str = "2.0.0"

    def __post_init__(self) -> None:
        object.__setattr__(self, "args", tuple(self.args))
        object.__setattr__(self, "env", MappingProxyType(dict(self.env or {})))
        if not _valid_id(self.server_id):
            raise ValueError("server_id must be a short stable identifier")
        for label, path in (("server command", self.command), ("MCP helper Python", self.helper_python)):
            if not path.is_absolute() or not path.is_file():
                raise FileNotFoundError(f"{label} must be an existing absolute file")
        if self.cwd is not None and (not self.cwd.is_absolute() or not self.cwd.is_dir()):
            raise FileNotFoundError("server cwd must be an existing absolute directory")
        if any(not isinstance(arg, str) or "\x00" in arg for arg in self.args):
            raise ValueError("server args must be NUL-free strings")
        if self.env is not None and any(
                not isinstance(key, str) or not key or "\x00" in key
                or not isinstance(value, str) or "\x00" in value
                for key, value in self.env.items()):
            raise ValueError("server env must contain NUL-free string keys and values")
        if not self.expected_sdk_version:
            raise ValueError("expected_sdk_version is required")

    def fingerprint(self) -> str:
        env_hash = _sha256_bytes(_canonical(dict(self.env or {})))
        identity = {
            "server_id": self.server_id,
            "command": str(self.command),
            "command_sha256": _sha256_file(self.command),
            "args": list(self.args),
            "env_sha256": env_hash,
            "cwd": str(self.cwd) if self.cwd else None,
            "helper_python": str(self.helper_python),
            "helper_python_sha256": _sha256_file(self.helper_python),
            "worker_sha256": _sha256_file(WORKER),
            "expected_sdk_version": self.expected_sdk_version,
        }
        return _sha256_bytes(_canonical(identity))


@dataclass(frozen=True)
class McpToolPermit:
    schema: Literal["kairo.mcp-tool-permit.v2", "kairo.mcp-tool-permit.v3"]
    request_id: str
    server_id: str
    tool_name: str
    arguments_sha256: str
    policy_sha256: str
    issued_at: float
    expires_at: float
    skill_contract_sha256: str | None = None
    skill_step_id: str | None = None
    tool_schema_sha256: str | None = None
    decision_receipt_sha256: str | None = None
    skill_goal_sha256: str | None = None
    goal_skill_binding_sha256: str | None = None
    skill_observation_sha256: str | None = None
    execution_deadline_monotonic: float | None = None
    skill_run_id: str | None = None


class McpToolBroker:
    """A transport boundary; no tool is callable until Kairo issues a scoped permit."""

    def __init__(self, server: McpServerSpec, *, allowed_tools: frozenset[str] = frozenset(),
                 legacy_transport_tools: frozenset[str] = frozenset(),
                 max_calls: int = 0, permit_ttl_seconds: float = 30.0,
                 timeout_seconds: float = 30.0, max_response_bytes: int = 1_000_000,
                 decision_receipt_verifier: KairoDecisionReceiptVerifier | None = None,
                 active_goal_hash_provider: Callable[[str], str] | None = None,
                 active_observation_hash_provider: Callable[[str], str] | None = None) -> None:
        if max_calls < 0 or max_calls > 128:
            raise ValueError("max_calls must be between 0 and 128")
        if permit_ttl_seconds <= 0 or permit_ttl_seconds > 120:
            raise ValueError("permit TTL must be positive and at most 120 seconds")
        if timeout_seconds <= 0 or timeout_seconds > 120:
            raise ValueError("helper timeout must be positive and at most 120 seconds")
        if max_response_bytes < 1024 or max_response_bytes > 8_000_000:
            raise ValueError("max_response_bytes must be between 1 KiB and 8 MB")
        allowed_tools = frozenset(allowed_tools)
        if any(not isinstance(name, str) or not name for name in allowed_tools):
            raise ValueError("allowlisted tool names must be non-empty strings")
        legacy_transport_tools = frozenset(legacy_transport_tools)
        if (any(not isinstance(name, str) or not name for name in legacy_transport_tools)
                or not legacy_transport_tools <= allowed_tools):
            raise ValueError("legacy transport tools must be a subset of the Kairo tool allowlist")
        self.server = server
        self.allowed_tools = allowed_tools
        self.legacy_transport_tools = legacy_transport_tools
        self.max_calls = max_calls
        self.permit_ttl_seconds = permit_ttl_seconds
        self.timeout_seconds = timeout_seconds
        self.max_response_bytes = max_response_bytes
        self.decision_receipt_verifier = decision_receipt_verifier
        self.active_goal_hash_provider = active_goal_hash_provider
        self.active_observation_hash_provider = active_observation_hash_provider
        self._issued: dict[str, McpToolPermit] = {}
        self._consumed: set[str] = set()
        self._used_decision_ids: set[str] = set()
        self._request_ids: set[str] = set()
        self._state_lock = Lock()

    def list_tools(self, *, timeout_seconds: float | None = None,
                   deadline_monotonic: float | None = None) -> list[dict[str, Any]]:
        """Return server-supplied metadata as untrusted data; it never authorizes a call."""
        result = self._invoke(
            {"operation": "list_tools", "request_id": f"catalog-{uuid4().hex}"},
            timeout_seconds=timeout_seconds, deadline_monotonic=deadline_monotonic)
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list) or any(not isinstance(item, dict) for item in tools):
            raise ValueError("MCP server returned a malformed tools catalog")
        return tools

    def authorize_call(self, request_id: str, tool_name: str, arguments: dict[str, Any],
                       now: float | None = None) -> McpToolPermit:
        """Issue an explicitly configured legacy permit, never a skill decision."""
        return self._issue_permit(request_id, tool_name, arguments, now=now)

    def authorize_skill_call(self, request_id: str, contract: SkillContract, step_id: str,
                             arguments: dict[str, Any], receipt: KairoDecisionReceipt, *,
                             run_id: str,
                             goal_skill_binding_sha256: str,
                             execution_deadline_monotonic: float,
                             now: float | None = None) -> McpToolPermit:
        """Issue a permit only for a signed Kairo-S decision matching its exact run and live MCP state."""
        verifier = self.decision_receipt_verifier
        if verifier is None:
            raise PermissionError("Kairo-S decision verification is not configured")
        goal_provider = self.active_goal_hash_provider
        if goal_provider is None:
            raise PermissionError("Kairo active-goal authority is not configured")
        observation_provider = self.active_observation_hash_provider
        if observation_provider is None:
            raise PermissionError("Kairo active-observation authority is not configured")
        if not isinstance(contract, SkillContract):
            raise ValueError("skill authorization requires a validated SkillContract")
        _validate_sha256(goal_skill_binding_sha256, "goal-skill binding hash")
        if not isinstance(receipt, KairoDecisionReceipt) or not verifier.verify(receipt):
            raise PermissionError("Kairo-S decision receipt is invalid or untrusted")
        current = time.time() if now is None else float(now)
        if current < receipt.issued_at or current >= receipt.expires_at:
            raise PermissionError("Kairo-S decision receipt is expired or not yet valid")
        if not _valid_id(request_id) or receipt.request_id != request_id:
            raise PermissionError("decision request id does not match the Kairo request")
        if not _valid_id(run_id):
            raise ValueError("skill run id must be a short stable identifier")
        if receipt.run_id != run_id:
            raise PermissionError("decision run id does not match the active skill run")
        if not isinstance(arguments, dict):
            raise ValueError("MCP arguments must be a JSON object")
        goal_sha256 = goal_provider(run_id)
        _validate_sha256(goal_sha256, "active goal hash")
        observation_sha256 = observation_provider(run_id)
        _validate_sha256(observation_sha256, "active observation hash")
        contract_hash = contract.fingerprint()
        if (receipt.goal_sha256 != goal_sha256
                or receipt.observation_sha256 != observation_sha256
                or receipt.contract_sha256 != contract_hash
                or receipt.goal_skill_binding_sha256 != goal_skill_binding_sha256
                or receipt.skill_id != contract.skill_id
                or receipt.skill_version != contract.version):
            raise PermissionError("decision receipt does not match the active goal and skill contract")

        step = _find_tool_step(contract.steps, step_id)
        if (type(execution_deadline_monotonic) not in {int, float}
                or not math.isfinite(execution_deadline_monotonic)):
            raise ValueError("skill execution deadline must be a finite monotonic timestamp")
        remaining_seconds = execution_deadline_monotonic - time.monotonic()
        if remaining_seconds <= 0:
            raise McpCallDeadlineExceededError("skill deadline elapsed before MCP authorization")
        maximum_seconds = min(step.max_duration_seconds,
                              contract.cost_budget.max_duration_seconds)
        if remaining_seconds > maximum_seconds:
            raise PermissionError("skill execution deadline exceeds the declared contract budget")
        if (step.step_id != receipt.step_id or step.server_id != self.server.server_id
                or receipt.server_id != self.server.server_id):
            raise PermissionError("skill step or decision receipt targets another MCP server")
        if step.tool_name != receipt.tool_name or step.tool_name not in self.allowed_tools:
            raise PermissionError("skill step tool does not match the decision or local allowlist")
        expected_argument_names = {binding.name for binding in step.arguments}
        if set(arguments) != expected_argument_names:
            raise PermissionError("MCP arguments do not match the skill step's declared arguments")
        arguments_hash = _sha256_bytes(_canonical(arguments))
        if receipt.arguments_sha256 != arguments_hash:
            raise PermissionError("MCP arguments differ from the Kairo-S decision")

        server_hash = self.server.fingerprint()
        if receipt.server_identity_sha256 != server_hash:
            raise PermissionError("MCP server identity differs from the Kairo-S decision")
        policy_hash = self._policy_fingerprint()
        if receipt.policy_sha256 != policy_hash:
            raise PermissionError("local MCP policy differs from the Kairo-S decision")
        bindings = [binding for binding in contract.tool_bindings
                    if binding.server_id == self.server.server_id
                    and binding.tool_name == step.tool_name]
        if len(bindings) != 1 or bindings[0].server_identity_sha256 != server_hash:
            raise PermissionError("skill contract does not bind this exact MCP server and tool")

        # Reserve the decision and request before the live schema lookup. A
        # concurrent caller cannot reuse this receipt while the first request
        # is waiting on the MCP server.
        with self._state_lock:
            if request_id in self._request_ids:
                raise ValueError("request_id must be unique")
            if receipt.decision_id in self._used_decision_ids:
                raise PermissionError("Kairo-S decision receipt has already been used")
            if len(self._request_ids) >= self.max_calls:
                raise PermissionError("MCP call budget exhausted")
            self._request_ids.add(request_id)
            self._used_decision_ids.add(receipt.decision_id)

        matches = [tool for tool in self.list_tools(
            timeout_seconds=min(self.timeout_seconds, remaining_seconds),
            deadline_monotonic=execution_deadline_monotonic)
                   if tool.get("name") == step.tool_name]
        if len(matches) != 1:
            raise PermissionError("MCP server did not expose exactly one matching tool descriptor")
        schema_hash = _sha256_bytes(_canonical(matches[0]))
        if (schema_hash != bindings[0].tool_schema_sha256
                or schema_hash != receipt.tool_schema_sha256):
            raise PermissionError("live MCP tool schema differs from the skill or Kairo-S decision")

        permit = self._make_permit(
            request_id, step.tool_name, arguments, current,
            skill_contract_sha256=contract_hash, skill_step_id=step.step_id,
            skill_run_id=run_id,
            tool_schema_sha256=schema_hash,
            decision_receipt_sha256=receipt.fingerprint(),
            skill_goal_sha256=goal_sha256,
            goal_skill_binding_sha256=goal_skill_binding_sha256,
            skill_observation_sha256=observation_sha256,
            execution_deadline_monotonic=execution_deadline_monotonic,
            expires_at=min(current + self.permit_ttl_seconds, receipt.expires_at),
        )
        with self._state_lock:
            self._issued[request_id] = permit
        return permit

    def _issue_permit(self, request_id: str, tool_name: str, arguments: dict[str, Any],
                      now: float | None = None) -> McpToolPermit:
        if not _valid_id(request_id):
            raise ValueError("request_id must be a short stable identifier")
        if tool_name not in self.allowed_tools:
            raise PermissionError("MCP tool is not allowlisted by Kairo")
        if tool_name not in self.legacy_transport_tools:
            raise PermissionError(
                "unbound MCP transport calls are disabled; a Kairo-S skill decision is required")
        if not isinstance(arguments, dict):
            raise ValueError("MCP arguments must be a JSON object")
        with self._state_lock:
            if request_id in self._request_ids:
                raise ValueError("request_id must be unique")
            if len(self._request_ids) >= self.max_calls:
                raise PermissionError("MCP call budget exhausted")
            self._request_ids.add(request_id)
        issued = time.time() if now is None else float(now)
        permit = self._make_permit(request_id, tool_name, arguments, issued)
        with self._state_lock:
            self._issued[request_id] = permit
        return permit

    def _make_permit(self, request_id: str, tool_name: str, arguments: dict[str, Any],
                     issued: float, *, skill_contract_sha256: str | None = None,
                     skill_step_id: str | None = None,
                     tool_schema_sha256: str | None = None,
                     decision_receipt_sha256: str | None = None,
                     skill_goal_sha256: str | None = None,
                     goal_skill_binding_sha256: str | None = None,
                     skill_observation_sha256: str | None = None,
                     execution_deadline_monotonic: float | None = None,
                     skill_run_id: str | None = None,
                     expires_at: float | None = None) -> McpToolPermit:
        return McpToolPermit(
            schema=("kairo.mcp-tool-permit.v3" if skill_run_id is not None
                    else "kairo.mcp-tool-permit.v2"),
            request_id=request_id,
            server_id=self.server.server_id,
            tool_name=tool_name,
            arguments_sha256=_sha256_bytes(_canonical(arguments)),
            policy_sha256=self._policy_fingerprint(),
            issued_at=issued,
            expires_at=(issued + self.permit_ttl_seconds
                        if expires_at is None else expires_at),
            skill_contract_sha256=skill_contract_sha256,
            skill_step_id=skill_step_id,
            tool_schema_sha256=tool_schema_sha256,
            decision_receipt_sha256=decision_receipt_sha256,
            skill_goal_sha256=skill_goal_sha256,
            goal_skill_binding_sha256=goal_skill_binding_sha256,
            skill_observation_sha256=skill_observation_sha256,
            execution_deadline_monotonic=execution_deadline_monotonic,
            skill_run_id=skill_run_id)

    def _policy_fingerprint(self) -> str:
        policy = {
            "server_fingerprint": self.server.fingerprint(),
            "allowed_tools": sorted(self.allowed_tools),
            "legacy_transport_tools": sorted(self.legacy_transport_tools),
            "max_calls": self.max_calls,
            "permit_ttl_seconds": self.permit_ttl_seconds,
            "timeout_seconds": self.timeout_seconds,
            "max_response_bytes": self.max_response_bytes,
        }
        return _sha256_bytes(_canonical(policy))

    def execute_call(self, permit: McpToolPermit, arguments: dict[str, Any],
                     now: float | None = None) -> dict[str, Any]:
        with self._state_lock:
            if not isinstance(permit, McpToolPermit) or self._issued.get(permit.request_id) != permit:
                raise PermissionError("permit was not issued by this Kairo broker")
            if permit.request_id in self._consumed:
                raise PermissionError("permit has already been consumed")
        current = time.time() if now is None else float(now)
        if current < permit.issued_at or current >= permit.expires_at:
            raise PermissionError("permit is expired or not yet valid")
        if permit.server_id != self.server.server_id or permit.tool_name not in self.allowed_tools:
            raise PermissionError("permit scope no longer matches the Kairo policy")
        if not isinstance(arguments, dict) or _sha256_bytes(_canonical(arguments)) != permit.arguments_sha256:
            raise PermissionError("arguments differ from the Kairo-authorized request")
        if self._policy_fingerprint() != permit.policy_sha256:
            raise PermissionError("server or Kairo call policy changed after authorization")

        skill_fields = (permit.skill_run_id, permit.skill_contract_sha256, permit.skill_step_id,
                        permit.tool_schema_sha256, permit.decision_receipt_sha256,
                        permit.skill_goal_sha256, permit.goal_skill_binding_sha256,
                        permit.skill_observation_sha256)
        if any(value is not None for value in skill_fields) and not all(
                isinstance(value, str) and value for value in skill_fields):
            raise PermissionError("skill permit binding is incomplete")
        if permit.skill_contract_sha256:
            if permit.schema != "kairo.mcp-tool-permit.v3" or not _valid_id(permit.skill_run_id):
                raise PermissionError("skill permit has no valid run-scoped identity")
            deadline = permit.execution_deadline_monotonic
            if (type(deadline) not in {int, float} or not math.isfinite(deadline)):
                raise PermissionError("skill permit has no valid execution deadline")
            remaining_seconds = deadline - time.monotonic()
            if remaining_seconds <= 0:
                raise McpCallDeadlineExceededError("skill deadline elapsed before MCP worker invocation")
            execution_timeout_seconds = min(self.timeout_seconds, remaining_seconds)
            if self.active_goal_hash_provider is None:
                raise PermissionError("Kairo active-goal authority is not configured")
            if self.active_observation_hash_provider is None:
                raise PermissionError("Kairo active-observation authority is not configured")
            current_goal_hash = self.active_goal_hash_provider(permit.skill_run_id)
            _validate_sha256(current_goal_hash, "active goal hash")
            if current_goal_hash != permit.skill_goal_sha256:
                raise PermissionError("active Kairo goal changed after skill authorization")
            current_observation_hash = self.active_observation_hash_provider(permit.skill_run_id)
            _validate_sha256(current_observation_hash, "active observation hash")
            if current_observation_hash != permit.skill_observation_sha256:
                raise PermissionError("Kairo observations changed after skill authorization")

        else:
            if permit.schema != "kairo.mcp-tool-permit.v2":
                raise PermissionError("raw transport permit has an unsupported schema")
            if permit.execution_deadline_monotonic is not None:
                raise PermissionError("raw transport permit must not carry a skill deadline")
            execution_timeout_seconds = self.timeout_seconds

        # Consume before crossing the process boundary. A timeout leaves outcome uncertain;
        # the same permit is never retried automatically.
        with self._state_lock:
            if self._issued.get(permit.request_id) != permit:
                raise PermissionError("permit was not issued by this Kairo broker")
            if permit.request_id in self._consumed:
                raise PermissionError("permit has already been consumed")
            self._consumed.add(permit.request_id)
        operation = {"operation": "call_tool_checked" if permit.skill_contract_sha256
                     else "call_tool", "request_id": permit.request_id,
                     "tool_name": permit.tool_name, "arguments": arguments}
        if permit.skill_contract_sha256:
            operation["expected_tool_schema_sha256"] = permit.tool_schema_sha256
        try:
            result = self._invoke(
                operation, timeout_seconds=execution_timeout_seconds,
                deadline_monotonic=(permit.execution_deadline_monotonic
                                    if permit.skill_contract_sha256 else None))
        except McpCallDeadlineExceededError:
            raise
        except Exception as exc:
            # The permit was consumed before crossing the worker boundary. A
            # timeout, process error, or lost response cannot prove that the
            # remote tool did not finish its side effect.
            raise McpCallOutcomeUnknownError(
                "MCP call crossed the worker boundary but returned no usable result"
            ) from exc
        if permit.skill_contract_sha256:
            if result.get("observed_tool_schema_sha256") != permit.tool_schema_sha256:
                raise McpCallOutcomeUnknownError(
                    "MCP worker returned a schema identity that does not match the consumed permit"
                )
            if not isinstance(result.get("tool_result"), dict):
                raise McpCallOutcomeUnknownError(
                    "MCP tool returned a result that could not be validated after execution"
                )
            result = result["tool_result"]
        return {"schema": "kairo.mcp-tool-result.v1", "request_id": permit.request_id,
                "server_id": permit.server_id, "tool_name": permit.tool_name,
                "verified": False, "result": result}

    def _invoke(self, operation: dict[str, Any], *, timeout_seconds: float | None = None,
                deadline_monotonic: float | None = None) -> dict[str, Any]:
        self._verify_origin_adapter_file()
        effective_timeout = self.timeout_seconds if timeout_seconds is None else timeout_seconds
        if (type(effective_timeout) not in {int, float}
                or not math.isfinite(effective_timeout)
                or effective_timeout <= 0 or effective_timeout > self.timeout_seconds):
            raise ValueError("MCP invocation timeout must be positive and within broker policy")
        if deadline_monotonic is not None:
            if (type(deadline_monotonic) not in {int, float}
                    or not math.isfinite(deadline_monotonic)):
                raise ValueError("MCP invocation deadline must be a finite monotonic timestamp")
            effective_timeout = min(effective_timeout, deadline_monotonic - time.monotonic())
            if effective_timeout <= 0:
                raise McpCallDeadlineExceededError("skill deadline elapsed before MCP worker invocation")
        request = {"schema": "kairo.mcp-sdk-worker.request.v1", "server": {
            "command": str(self.server.command), "args": list(self.server.args),
            "env": dict(self.server.env or {}),
            "cwd": str(self.server.cwd) if self.server.cwd else None,
        }, "operation": operation, "request_id": operation.get("request_id"),
            "expected_sdk_version": self.server.expected_sdk_version,
            "timeout_seconds": effective_timeout,
            "max_response_bytes": self.max_response_bytes}
        if deadline_monotonic is not None:
            request["deadline_monotonic"] = deadline_monotonic
        encoded = _canonical(request) + b"\n"
        if len(encoded) > MAX_REQUEST_BYTES:
            raise ValueError("MCP helper request exceeds the local payload limit")
        env = _helper_environment()
        try:
            completed = subprocess.run(
                [str(self.server.helper_python), str(WORKER)], input=encoded,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=str(WORKER.parent),
                env=env, timeout=effective_timeout + 5, check=False)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError("MCP helper timed out; no automatic tool retry was attempted") from exc
        if completed.returncode != 0:
            raise RuntimeError(f"MCP helper exited with status {completed.returncode}")
        if len(completed.stdout) > self.max_response_bytes:
            raise ValueError("MCP helper response exceeded the local payload limit")
        try:
            response = json.loads(completed.stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("MCP helper returned malformed JSON") from exc
        if (not isinstance(response, dict)
                or response.get("schema") != "kairo.mcp-sdk-worker.response.v1"
                or response.get("sdk_version") != self.server.expected_sdk_version):
            raise ValueError("MCP helper response schema or SDK version mismatch")
        if response.get("ok") is not True:
            if response.get("error_type") == "CallDeadlineExceededBeforeInvocation":
                raise McpCallDeadlineExceededError(
                    "skill deadline elapsed before the MCP tool call began")
            raise RuntimeError(f"MCP helper request failed: {response.get('error_type', 'unknown')}")
        if response.get("result_request") != operation.get("request_id"):
            raise ValueError("MCP helper response request binding mismatch")
        result = response.get("result")
        if not isinstance(result, dict):
            raise ValueError("MCP helper result must be an object")
        return result

    def _verify_origin_adapter_file(self) -> None:
        """Verify a Kairo-origin adapter's pinned source bytes before each spawn."""
        selector_names = {
            "AES_PI_RELAY_CONFIG_PATH",
            "AES_PI_RELAY_CONFIG_SHA256",
            "AES_PI_RELAY_CONFIG_CLIENT_SID",
            "AES_PI_RELAY_ADAPTER_SHA256",
        }
        env = dict(self.server.env or {})
        if not (selector_names & env.keys()):
            return
        if not selector_names <= env.keys():
            raise PermissionError("per-origin MCP adapter binding is incomplete")
        expected = env["AES_PI_RELAY_ADAPTER_SHA256"]
        if re.fullmatch(r"[0-9a-f]{64}", expected) is None:
            raise PermissionError("per-origin MCP adapter digest is malformed")
        if (len(self.server.args) != 3 or self.server.args[:2] != ("-I", "-B")
                or not Path(self.server.args[2]).is_absolute()
                or not Path(self.server.args[2]).is_file()):
            raise PermissionError("per-origin MCP adapter command is not the pinned file form")
        if _sha256_file(Path(self.server.args[2])) != expected:
            raise PermissionError("per-origin MCP adapter bytes differ from the pinned digest")


def _helper_environment() -> dict[str, str]:
    """Pass only platform runtime variables to the SDK helper, not unrelated credentials."""
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA",
               "USERPROFILE", "HOME", "TMPDIR", "LANG", "LC_ALL"}
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}
