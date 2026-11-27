"""Deterministic runner for Kairo-owned typed tool-skill contracts.

This module contains no planner and no default authority. A caller must inject
Kairo's active-goal/observation authority, a verifier for each untrusted tool
result, and the contract's independent completion verifier. All tool calls pass
through both the skill-bound MCP permit and Kairo's central ToolBroker.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
import math
import re
import time
from typing import Any, Literal, Mapping, Protocol
from uuid import uuid4

from .broker import ToolBroker, ToolRequest
from .goal_skill_binding import KairoGoalSkillBinding
from .mcp_decision import KairoDecisionReceipt
from .mcp_gateway import (McpCallDeadlineExceededError, McpCallOutcomeUnknownError,
                          McpToolBroker)
from .skill_contract import (
    AbortStep,
    BranchStep,
    Predicate,
    RepeatStep,
    SkillContract,
    StopStep,
    ToolCallStep,
    ValueRef,
)
from .task_goal import KairoTaskGoal


MAX_EXECUTION_JSON_BYTES = 1_000_000
MAX_RUN_OUTPUT_BYTES = 8_000_000
MAX_EVIDENCE_REFS = 4096
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
_MISSING = object()


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _sha256(value: bytes) -> str:
    return sha256(value).hexdigest()


def _require_digest(value: object, label: str) -> None:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise ValueError(f"{label} must be a lowercase SHA-256 digest")


def _require_json_value(value: Any, label: str) -> None:
    if value is None or type(value) in {bool, int, str}:
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError(f"{label} must not contain non-finite numbers")
        return
    if type(value) is list:
        for item in value:
            _require_json_value(item, label)
        return
    if type(value) is dict:
        if any(not isinstance(key, str) for key in value):
            raise ValueError(f"{label} object keys must be strings")
        for item in value.values():
            _require_json_value(item, label)
        return
    raise ValueError(f"{label} contains a non-JSON value")


def _copy_json_object(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    _require_json_value(value, label)
    encoded = _canonical(value)
    if len(encoded) > MAX_EXECUTION_JSON_BYTES:
        raise ValueError(f"{label} exceeds the local JSON size limit")
    decoded = json.loads(encoded.decode("utf-8"))
    if not isinstance(decoded, dict):
        raise ValueError(f"{label} must be a JSON object")
    return decoded


@dataclass(frozen=True)
class VerifiedStepObservation:
    """A Kairo-approved, source-referenced projection of one raw tool result."""

    request_id: str
    step_id: str
    verifier_id: str
    raw_result_sha256: str
    values: dict[str, Any]
    evidence_refs: tuple[str, ...]
    observation_sha256: str
    independent: bool = True

    def __post_init__(self) -> None:
        for label, value in (("request id", self.request_id),
                             ("step id", self.step_id),
                             ("verifier id", self.verifier_id)):
            if not isinstance(value, str) or _ID_RE.fullmatch(value) is None:
                raise ValueError(f"{label} must be a stable identifier")
        _require_digest(self.raw_result_sha256, "raw tool-result hash")
        _require_digest(self.observation_sha256, "verified observation hash")
        values = _copy_json_object(self.values, "verified observation")
        object.__setattr__(self, "values", values)
        refs = tuple(self.evidence_refs)
        if (not refs or len(refs) > MAX_EVIDENCE_REFS
                or any(not isinstance(ref, str) or not ref.strip() or len(ref) > 4096
                       for ref in refs)):
            raise ValueError("verified observations require source evidence references")
        object.__setattr__(self, "evidence_refs", refs)
        if self.independent is not True:
            raise ValueError("tool-result observations must be independently checked")

    def fingerprint_payload(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "step_id": self.step_id,
            "verifier_id": self.verifier_id,
            "raw_result_sha256": self.raw_result_sha256,
            "values": self.values,
            "evidence_refs": list(self.evidence_refs),
            "independent": self.independent,
        }

    def expected_fingerprint(self) -> str:
        return _sha256(_canonical(self.fingerprint_payload()))


@dataclass(frozen=True)
class SkillVerificationVerdict:
    """Independent result for all claims the contract requires at completion."""

    run_id: str
    contract_sha256: str
    goal_sha256: str
    goal_skill_binding_sha256: str
    verifier_id: str
    outcome: Literal["verified", "refuted", "unknown"]
    verified_claim_ids: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    independent: bool = True

    def __post_init__(self) -> None:
        for label, value in (("run id", self.run_id), ("verifier id", self.verifier_id)):
            if not isinstance(value, str) or _ID_RE.fullmatch(value) is None:
                raise ValueError(f"{label} must be a stable identifier")
        _require_digest(self.contract_sha256, "verdict contract hash")
        _require_digest(self.goal_sha256, "verdict goal hash")
        _require_digest(self.goal_skill_binding_sha256, "verdict goal-skill binding hash")
        if self.outcome not in {"verified", "refuted", "unknown"}:
            raise ValueError("unsupported completion verdict")
        claim_ids = tuple(self.verified_claim_ids)
        if (len(claim_ids) != len(set(claim_ids))
                or any(not isinstance(item, str) or _ID_RE.fullmatch(item) is None
                       for item in claim_ids)):
            raise ValueError("verdict claim ids must be unique stable identifiers")
        object.__setattr__(self, "verified_claim_ids", claim_ids)
        refs = tuple(self.evidence_refs)
        if (len(refs) > MAX_EVIDENCE_REFS
                or any(not isinstance(ref, str) or not ref.strip() or len(ref) > 4096
                       for ref in refs)):
            raise ValueError("verdict evidence references are malformed")
        object.__setattr__(self, "evidence_refs", refs)
        if self.independent is not True:
            raise ValueError("completion verdict must be independently checked")


class KairoSkillDecisionAuthority(Protocol):
    """Kairo-owned, run-scoped goal, observation, decision, and scratch state."""

    def begin_skill_run(self, *, run_id: str, task_goal: KairoTaskGoal,
                        goal_skill_binding: KairoGoalSkillBinding,
                        contract: SkillContract,
                        parameters: Mapping[str, Any]) -> tuple[str, str]:
        """Bind one run and return its authoritative goal and observation hashes."""
        ...

    def active_goal_sha256(self, run_id: str) -> str:
        ...

    def active_observation_sha256(self, run_id: str) -> str:
        ...

    def authorize_tool_step(self, *, request_id: str, run_id: str,
                            contract: SkillContract,
                            step: ToolCallStep, arguments: Mapping[str, Any],
                            prior_outputs: Mapping[str, Mapping[str, Any]],
                            goal_sha256: str,
                            goal_skill_binding_sha256: str,
                            observation_sha256: str) -> KairoDecisionReceipt:
        """Return an allow receipt only after Kairo decides this step is valid now."""
        ...

    def accept_verified_observation(self, *, run_id: str, contract: SkillContract,
                                    step: ToolCallStep,
                                    observation: VerifiedStepObservation) -> None:
        """Update invocation-scoped observations; do not promote canonical memory."""
        ...

    def finish_skill_run(self, *, run_id: str, status: str) -> None:
        """Close invocation-scoped state without deciding canonical admission."""
        ...


class ToolResultVerifier(Protocol):
    """Independently extract only evidence-supported fields from untrusted output."""

    verifier_id: str

    def verify_tool_result(self, *, contract: SkillContract, step: ToolCallStep,
                           request_id: str, raw_result: Mapping[str, Any]
                           ) -> VerifiedStepObservation:
        ...


class IndependentSkillVerifier(Protocol):
    """Independently audit task effects, non-effects, and protected state."""

    verifier_id: str

    def verify_completion(self, *, run_id: str, task_goal: KairoTaskGoal,
                          goal_skill_binding: KairoGoalSkillBinding,
                          contract: SkillContract,
                          goal_sha256: str,
                          goal_skill_binding_sha256: str,
                          outputs: Mapping[str, Mapping[str, Any]],
                          step_records: tuple[SkillStepAudit, ...]
                          ) -> SkillVerificationVerdict:
        ...


@dataclass(frozen=True)
class SkillStepAudit:
    step_id: str
    request_id: str
    server_id: str
    tool_name: str
    status: str
    arguments_sha256: str
    decision_receipt_sha256: str | None
    result_sha256: str | None
    observation_sha256: str | None
    duration_ms: int
    cost_units: int


@dataclass(frozen=True)
class SkillControlAudit:
    step_id: str
    kind: str
    outcome: str
    iteration: int | None = None
    basis_sha256: str | None = None
    reason_code: str | None = None


@dataclass(frozen=True)
class SkillExecutionReceipt:
    schema: Literal["kairo.skill-execution-receipt.v2"]
    run_id: str
    skill_id: str
    skill_version: str
    contract_sha256: str
    goal_sha256: str | None
    status: Literal[
        "verified", "refuted", "unknown", "stopped", "aborted",
        "denied", "failed", "budget_exceeded",
    ]
    started_at: float
    finished_at: float
    duration_ms: int
    authorization_attempts: int
    tool_call_attempts: int
    cost_units: int
    step_records: tuple[SkillStepAudit, ...]
    control_records: tuple[SkillControlAudit, ...]
    output_observation_hashes: tuple[tuple[str, str], ...]
    verification: SkillVerificationVerdict | None
    failure_code: str | None = None
    terminal_reason_code: str | None = None
    goal_skill_binding_sha256: str | None = None

    @property
    def verified(self) -> bool:
        return self.status == "verified"

    def to_json(self) -> str:
        return _canonical(asdict(self)).decode("utf-8")

    def fingerprint(self) -> str:
        return _sha256(self.to_json().encode("utf-8"))


@dataclass
class _RunState:
    run_id: str
    contract: SkillContract
    goal_sha256: str
    goal_skill_binding_sha256: str
    parameters: dict[str, Any]
    started_monotonic: float
    outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    step_records: list[SkillStepAudit] = field(default_factory=list)
    control_records: list[SkillControlAudit] = field(default_factory=list)
    authorization_attempts: int = 0
    tool_call_attempts: int = 0
    cost_units: int = 0
    terminal_status: str | None = None
    terminal_reason_code: str | None = None
    observation_hashes: dict[str, str] = field(default_factory=dict)


class _RunAbort(Exception):
    def __init__(self, status: str, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


class SkillExecutor:
    """Interpret bounded contracts without making plans or bypassing Kairo-S."""

    def __init__(self, *, decision_authority: KairoSkillDecisionAuthority,
                 tool_broker: ToolBroker,
                 mcp_brokers: Mapping[str, McpToolBroker],
                 result_verifier: ToolResultVerifier,
                 completion_verifier: IndependentSkillVerifier) -> None:
        brokers = dict(mcp_brokers)
        if any(server_id != broker.server.server_id for server_id, broker in brokers.items()):
            raise ValueError("MCP broker map keys must match configured server ids")
        if not brokers:
            raise ValueError("at least one Kairo-registered MCP broker is required")
        if (result_verifier is completion_verifier
                or result_verifier is decision_authority
                or completion_verifier is decision_authority):
            raise ValueError("decision authority and both verifier roles must be separate objects")
        self.decision_authority = decision_authority
        self.tool_broker = tool_broker
        self.mcp_brokers = brokers
        self.result_verifier = result_verifier
        self.completion_verifier = completion_verifier
        result_verifier_id = getattr(result_verifier, "verifier_id", None)
        completion_verifier_id = getattr(completion_verifier, "verifier_id", None)
        if (not isinstance(result_verifier_id, str)
                or _ID_RE.fullmatch(result_verifier_id) is None):
            raise ValueError("tool-result verifier requires a stable verifier_id")
        if (not isinstance(completion_verifier_id, str)
                or _ID_RE.fullmatch(completion_verifier_id) is None):
            raise ValueError("completion verifier requires a stable verifier_id")
        if result_verifier_id == completion_verifier_id:
            raise ValueError("tool-result and completion verifiers require distinct ids")

    def execute(self, contract: SkillContract,
                parameters: Mapping[str, Any], *, task_goal: KairoTaskGoal,
                goal_skill_binding: KairoGoalSkillBinding) -> SkillExecutionReceipt:
        if not isinstance(contract, SkillContract):
            raise ValueError("execution requires a validated SkillContract")
        if type(task_goal) is not KairoTaskGoal:
            raise ValueError("execution requires a typed KairoTaskGoal")
        if type(goal_skill_binding) is not KairoGoalSkillBinding:
            raise ValueError("execution requires a typed KairoGoalSkillBinding")
        normalized = self._validate_parameters(contract, parameters)
        input_validator = getattr(self.result_verifier, "validate_skill_parameters", None)
        if callable(input_validator):
            input_validator(contract=contract, parameters=normalized)
        run_id = f"skillrun-{uuid4().hex}"
        contract_hash = contract.fingerprint()
        expected_goal_hash = task_goal.fingerprint()
        started_at = time.time()
        started_monotonic = time.monotonic()
        initial_goal: str | None = None
        binding_hash: str | None = None
        state: _RunState | None = None
        verification: SkillVerificationVerdict | None = None
        status: str = "failed"
        failure_code: str | None = None
        terminal_reason_code: str | None = None
        begun = False

        try:
            initial_goal = expected_goal_hash
            binding_hash = goal_skill_binding.fingerprint()
            try:
                goal_skill_binding.validate_for(goal=task_goal, contract=contract)
            except ValueError as exc:
                raise _RunAbort("denied", "goal_skill_binding_invalid") from exc
            goal_hash, observation_hash = self.decision_authority.begin_skill_run(
                run_id=run_id, task_goal=task_goal,
                goal_skill_binding=goal_skill_binding,
                contract=contract, parameters=normalized)
            begun = True
            _require_digest(goal_hash, "active goal hash")
            _require_digest(observation_hash, "active observation hash")
            if goal_hash != expected_goal_hash:
                raise _RunAbort("denied", "authority_goal_mismatch_at_start")
            if (self.decision_authority.active_goal_sha256(run_id) != expected_goal_hash
                    or self.decision_authority.active_observation_sha256(run_id) != observation_hash):
                raise _RunAbort("denied", "authority_context_changed_at_start")
            state = _RunState(run_id, contract, goal_hash, binding_hash,
                              normalized, started_monotonic)
            self._execute_sequence(contract.steps, state)

            if state.terminal_status is not None:
                status = state.terminal_status
                terminal_reason_code = state.terminal_reason_code
            else:
                self._assert_active_context(state)
                completion_outputs = self._copy_outputs(state.outputs)
                try:
                    verification = self.completion_verifier.verify_completion(
                        run_id=run_id, task_goal=task_goal,
                        goal_skill_binding=goal_skill_binding,
                        contract=contract, goal_sha256=goal_hash,
                        goal_skill_binding_sha256=binding_hash,
                        outputs=completion_outputs,
                        step_records=tuple(state.step_records))
                except Exception as exc:
                    # Tool steps may already have run; verifier failure cannot prove denial.
                    verification = None
                    raise _RunAbort("unknown", "completion_verifier_failed") from exc
                try:
                    self._validate_verdict(contract, run_id, goal_hash,
                                           binding_hash, verification)
                except Exception as exc:
                    # Do not retain malformed or mismatched output as accepted evidence.
                    verification = None
                    raise _RunAbort("unknown", "completion_verdict_invalid") from exc
                status = verification.outcome
                if self._elapsed(state) > contract.cost_budget.max_duration_seconds:
                    status = "budget_exceeded"
                    failure_code = "skill_duration_budget_exceeded"
        except _RunAbort as exc:
            status = exc.status
            failure_code = exc.code
        except PermissionError as exc:
            status = "denied"
            failure_code = type(exc).__name__
        except Exception as exc:
            status = "failed"
            failure_code = type(exc).__name__
        finally:
            if begun:
                try:
                    self.decision_authority.finish_skill_run(run_id=run_id, status=status)
                except Exception:
                    status = "failed"
                    failure_code = "authority_finalize_failed"

        finished_at = time.time()
        duration_ms = max(0, int((time.monotonic() - started_monotonic) * 1000))
        return SkillExecutionReceipt(
            "kairo.skill-execution-receipt.v2", run_id, contract.skill_id,
            contract.version, contract_hash, initial_goal, status,
            started_at, finished_at, duration_ms,
            state.authorization_attempts if state else 0,
            state.tool_call_attempts if state else 0,
            state.cost_units if state else 0,
            tuple(state.step_records) if state else (),
            tuple(state.control_records) if state else (),
            tuple(sorted(state.observation_hashes.items())) if state else (),
            verification, failure_code,
            terminal_reason_code or (state.terminal_reason_code if state else None),
            binding_hash,
        )

    def _validate_parameters(self, contract: SkillContract,
                             parameters: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(parameters, Mapping):
            raise ValueError("skill parameters must be a mapping")
        if any(not isinstance(name, str) for name in parameters):
            raise ValueError("skill parameter names must be strings")
        supplied = _copy_json_object(dict(parameters), "skill parameters")
        declared = {item.name: item for item in contract.parameters}
        if set(supplied) - set(declared):
            raise ValueError("unknown skill parameter")
        result: dict[str, Any] = {}
        for name, parameter in declared.items():
            if name not in supplied:
                if parameter.default_json is not None:
                    supplied[name] = json.loads(parameter.default_json)
                elif parameter.required:
                    raise ValueError(f"required skill parameter is missing: {name}")
                else:
                    continue
            value = supplied[name]
            if not self._matches_json_type(value, parameter.json_type):
                raise ValueError(f"skill parameter has the wrong type: {name}")
            if parameter.enum_json and not any(
                    self._json_equal(value, json.loads(item))
                    for item in parameter.enum_json):
                raise ValueError(f"skill parameter is outside its declared values: {name}")
            result[name] = value
        _copy_json_object(result, "normalized skill parameters")
        return result

    @staticmethod
    def _matches_json_type(value: Any, json_type: str) -> bool:
        if json_type == "null":
            return value is None
        if json_type == "boolean":
            return type(value) is bool
        if json_type == "integer":
            return type(value) is int
        if json_type == "number":
            return type(value) in {int, float} and math.isfinite(value)
        if json_type == "string":
            return isinstance(value, str)
        if json_type == "array":
            return isinstance(value, list)
        if json_type == "object":
            return isinstance(value, dict)
        return False

    @staticmethod
    def _json_equal(left: Any, right: Any) -> bool:
        if isinstance(left, bool) or isinstance(right, bool):
            return type(left) is type(right) and left == right
        if type(left) in {int, float} and type(right) in {int, float}:
            return left == right
        if isinstance(left, list) and isinstance(right, list):
            return (len(left) == len(right)
                    and all(SkillExecutor._json_equal(a, b) for a, b in zip(left, right)))
        if isinstance(left, dict) and isinstance(right, dict):
            return (left.keys() == right.keys()
                    and all(SkillExecutor._json_equal(left[key], right[key]) for key in left))
        return type(left) is type(right) and left == right

    @staticmethod
    def _copy_outputs(outputs: Mapping[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        copied = {step_id: _copy_json_object(values, "prior verified step outputs")
                  for step_id, values in outputs.items()}
        if len(_canonical(copied)) > MAX_RUN_OUTPUT_BYTES:
            raise _RunAbort("budget_exceeded", "skill_observation_memory_budget_exceeded")
        return copied

    def _assert_active_context(self, state: _RunState) -> None:
        if self.decision_authority.active_goal_sha256(state.run_id) != state.goal_sha256:
            raise _RunAbort("denied", "active_goal_changed_during_skill_run")
        _require_digest(self.decision_authority.active_observation_sha256(state.run_id),
                        "active observation hash")

    @staticmethod
    def _elapsed(state: _RunState) -> float:
        return time.monotonic() - state.started_monotonic

    def _execute_sequence(self, steps: tuple[Any, ...], state: _RunState) -> None:
        for step in steps:
            self._assert_active_context(state)
            if isinstance(step, ToolCallStep):
                self._execute_tool_step(step, state)
            elif isinstance(step, BranchStep):
                selected, basis_hash = self._evaluate_predicate(step.predicate, state)
                state.control_records.append(SkillControlAudit(
                    step.step_id, "branch", "true" if selected else "false",
                    basis_sha256=basis_hash))
                self._execute_sequence(step.when_true if selected else step.when_false, state)
                if state.terminal_status is not None:
                    return
            elif isinstance(step, RepeatStep):
                self._execute_repeat(step, state)
                if state.terminal_status is not None:
                    return
            elif isinstance(step, StopStep):
                state.control_records.append(SkillControlAudit(
                    step.step_id, "stop", "stopped", reason_code=step.reason_code))
                state.terminal_status = "stopped"
                state.terminal_reason_code = step.reason_code
                return
            elif isinstance(step, AbortStep):
                state.control_records.append(SkillControlAudit(
                    step.step_id, "abort", "aborted", reason_code=step.reason_code))
                state.terminal_status = "aborted"
                state.terminal_reason_code = step.reason_code
                return
            else:
                raise _RunAbort("denied", "unsupported_contract_step")

    def _execute_repeat(self, step: RepeatStep, state: _RunState) -> None:
        for iteration in range(1, step.max_iterations + 1):
            self._execute_sequence(step.body, state)
            if state.terminal_status is not None:
                return
            should_continue, basis_hash = self._evaluate_predicate(step.continue_while, state)
            if not should_continue:
                state.control_records.append(SkillControlAudit(
                    step.step_id, "repeat", "finished", iteration, basis_hash))
                return
            if iteration == step.max_iterations:
                outcome = "limit_abort" if step.on_limit == "abort" else "limit_stop"
                state.control_records.append(SkillControlAudit(
                    step.step_id, "repeat", outcome, iteration, basis_hash,
                    "max_iterations"))
                state.terminal_status = "aborted" if step.on_limit == "abort" else "stopped"
                state.terminal_reason_code = "max_iterations"
                return
            state.control_records.append(SkillControlAudit(
                step.step_id, "repeat", "continue", iteration, basis_hash))

    def _execute_tool_step(self, step: ToolCallStep, state: _RunState) -> None:
        step_started = time.monotonic()
        execution_deadline = min(
            step_started + step.max_duration_seconds,
            state.started_monotonic + state.contract.cost_budget.max_duration_seconds)
        gateway = self.mcp_brokers.get(step.server_id)
        if gateway is None:
            raise _RunAbort("denied", "skill_server_not_registered")
        if self._elapsed(state) >= state.contract.cost_budget.max_duration_seconds:
            raise _RunAbort("budget_exceeded", "skill_duration_budget_exceeded")
        if state.tool_call_attempts >= state.contract.cost_budget.max_tool_calls:
            raise _RunAbort("budget_exceeded", "skill_tool_call_budget_exceeded")
        if state.cost_units + step.cost_units > state.contract.cost_budget.max_cost_units:
            raise _RunAbort("budget_exceeded", "skill_cost_budget_exceeded")

        arguments = self._resolve_arguments(step, state)
        arguments_hash = _sha256(_canonical(arguments))
        request_id = f"{state.run_id}-{state.authorization_attempts + 1}"
        goal_hash = self.decision_authority.active_goal_sha256(state.run_id)
        observation_hash = self.decision_authority.active_observation_sha256(state.run_id)
        if goal_hash != state.goal_sha256:
            raise _RunAbort("denied", "active_goal_changed_before_authorization")
        _require_digest(observation_hash, "active observation hash")

        state.authorization_attempts += 1
        auth_started = time.monotonic()
        decision_receipt: KairoDecisionReceipt | None = None
        permit = None
        try:
            decision_receipt = self.decision_authority.authorize_tool_step(
                request_id=request_id, run_id=state.run_id,
                contract=state.contract, step=step,
                arguments=arguments, prior_outputs=self._copy_outputs(state.outputs),
                goal_sha256=goal_hash,
                goal_skill_binding_sha256=state.goal_skill_binding_sha256,
                observation_sha256=observation_hash)
            if not isinstance(decision_receipt, KairoDecisionReceipt):
                raise PermissionError("Kairo authority did not return a typed decision receipt")
            if decision_receipt.run_id != state.run_id:
                raise PermissionError("Kairo authority returned a decision for another skill run")
            permit = gateway.authorize_skill_call(
                request_id, state.contract, step.step_id, arguments, decision_receipt,
                run_id=state.run_id,
                goal_skill_binding_sha256=state.goal_skill_binding_sha256,
                execution_deadline_monotonic=execution_deadline)
        except McpCallDeadlineExceededError as exc:
            state.step_records.append(SkillStepAudit(
                step.step_id, request_id, step.server_id, step.tool_name,
                "authorized_not_executed", arguments_hash,
                decision_receipt.fingerprint() if decision_receipt else None,
                None, None, max(0, int((time.monotonic() - auth_started) * 1000)), 0))
            raise _RunAbort("budget_exceeded", "skill_duration_budget_exceeded") from exc
        except PermissionError as exc:
            state.step_records.append(SkillStepAudit(
                step.step_id, request_id, step.server_id, step.tool_name, "denied",
                arguments_hash,
                decision_receipt.fingerprint() if decision_receipt else None,
                None, None, max(0, int((time.monotonic() - auth_started) * 1000)), 0))
            raise _RunAbort("denied", type(exc).__name__) from exc
        except Exception as exc:
            state.step_records.append(SkillStepAudit(
                step.step_id, request_id, step.server_id, step.tool_name,
                "authorization_failed", arguments_hash,
                decision_receipt.fingerprint() if decision_receipt else None,
                None, None, max(0, int((time.monotonic() - auth_started) * 1000)), 0))
            if time.monotonic() >= execution_deadline:
                raise _RunAbort("budget_exceeded", "skill_duration_budget_exceeded") from exc
            raise _RunAbort("failed", type(exc).__name__) from exc

        if time.monotonic() >= execution_deadline:
            state.step_records.append(SkillStepAudit(
                step.step_id, request_id, step.server_id, step.tool_name,
                "authorized_not_executed", arguments_hash,
                decision_receipt.fingerprint(), None, None,
                max(0, int((time.monotonic() - auth_started) * 1000)), 0))
            raise _RunAbort("budget_exceeded", "skill_duration_budget_exceeded")

        call_started = time.monotonic()
        state.tool_call_attempts += 1
        state.cost_units += step.cost_units
        try:
            raw_result = self.tool_broker.execute(ToolRequest(
                request_id=request_id, tool=f"mcp:{step.server_id}",
                arguments=arguments, authorization=permit,
                skill_contract_sha256=state.contract.fingerprint(),
                skill_step_id=step.step_id,
                goal_skill_binding_sha256=state.goal_skill_binding_sha256,
                skill_run_id=state.run_id))
        except McpCallDeadlineExceededError as exc:
            state.tool_call_attempts -= 1
            state.cost_units -= step.cost_units
            state.step_records.append(SkillStepAudit(
                step.step_id, request_id, step.server_id, step.tool_name,
                "authorized_not_executed", arguments_hash, decision_receipt.fingerprint(),
                None, None, max(0, int((time.monotonic() - call_started) * 1000)), 0))
            raise _RunAbort("budget_exceeded", "skill_duration_budget_exceeded") from exc
        except McpCallOutcomeUnknownError as exc:
            state.step_records.append(SkillStepAudit(
                step.step_id, request_id, step.server_id, step.tool_name,
                "outcome_unknown", arguments_hash, decision_receipt.fingerprint(),
                None, None, max(0, int((time.monotonic() - call_started) * 1000)),
                step.cost_units))
            raise _RunAbort("unknown", "mcp_call_outcome_unknown") from exc
        except PermissionError as exc:
            state.step_records.append(SkillStepAudit(
                step.step_id, request_id, step.server_id, step.tool_name,
                "denied", arguments_hash, decision_receipt.fingerprint(),
                None, None, max(0, int((time.monotonic() - call_started) * 1000)),
                step.cost_units))
            raise _RunAbort("denied", type(exc).__name__) from exc
        except Exception as exc:
            state.step_records.append(SkillStepAudit(
                step.step_id, request_id, step.server_id, step.tool_name,
                "execution_error", arguments_hash, decision_receipt.fingerprint(),
                None, None, max(0, int((time.monotonic() - call_started) * 1000)),
                step.cost_units))
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            raise _RunAbort("failed", type(exc).__name__) from exc

        result_hash = _sha256(_canonical(raw_result))
        call_duration = time.monotonic() - call_started
        try:
            contextual_verifier = getattr(
                self.result_verifier, "verify_tool_result_with_context", None)
            if callable(contextual_verifier):
                observation = contextual_verifier(
                    contract=state.contract,
                    step=step,
                    request_id=request_id,
                    run_id=state.run_id,
                    arguments=arguments,
                    prior_outputs=self._copy_outputs(state.outputs),
                    raw_result=raw_result,
                )
            else:
                observation = self.result_verifier.verify_tool_result(
                    contract=state.contract, step=step, request_id=request_id,
                    raw_result=raw_result)
            self._validate_observation(step, request_id, result_hash, observation)
            observation_hash = observation.expected_fingerprint()
            observation_values = _copy_json_object(
                observation.values, "accepted verified step observation")
            self.decision_authority.accept_verified_observation(
                run_id=state.run_id, contract=state.contract, step=step,
                observation=observation)
            if observation.expected_fingerprint() != observation_hash:
                raise PermissionError("accepted observation changed after verification")
            state.outputs[step.step_id] = observation_values
        except Exception as exc:
            state.step_records.append(SkillStepAudit(
                step.step_id, request_id, step.server_id, step.tool_name,
                "observation_rejected", arguments_hash, decision_receipt.fingerprint(),
                result_hash, None, max(0, int(call_duration * 1000)), step.cost_units))
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            raise _RunAbort("unknown", type(exc).__name__) from exc

        state.observation_hashes[step.step_id] = observation_hash
        step_duration = time.monotonic() - step_started
        state.step_records.append(SkillStepAudit(
            step.step_id, request_id, step.server_id, step.tool_name, "observed",
            arguments_hash, decision_receipt.fingerprint(), result_hash,
            observation_hash, max(0, int(step_duration * 1000)), step.cost_units))
        if (step_duration > step.max_duration_seconds
                or self._elapsed(state) > state.contract.cost_budget.max_duration_seconds):
            raise _RunAbort("budget_exceeded", "skill_duration_budget_exceeded")
        self._assert_active_context(state)

    def _resolve_arguments(self, step: ToolCallStep,
                           state: _RunState) -> dict[str, Any]:
        arguments: dict[str, Any] = {}
        for binding in step.arguments:
            if binding.literal_json is not None:
                value = json.loads(binding.literal_json)
            else:
                value = self._resolve_ref(binding.source, state)
                if value is _MISSING:
                    raise _RunAbort("unknown", "tool_argument_source_unobserved")
            arguments[binding.name] = value
        return _copy_json_object(arguments, "resolved MCP arguments")

    def _resolve_ref(self, reference: ValueRef | None,
                     state: _RunState) -> Any:
        if reference is None:
            return _MISSING
        if reference.kind == "parameter":
            base = state.parameters.get(reference.name, _MISSING)
        else:
            base = state.outputs.get(reference.step_id, _MISSING)
        if base is _MISSING:
            return _MISSING
        for part in reference.path:
            if isinstance(base, dict) and isinstance(part, str):
                base = base.get(part, _MISSING)
            elif isinstance(base, list) and type(part) is int and 0 <= part < len(base):
                base = base[part]
            else:
                return _MISSING
            if base is _MISSING:
                return _MISSING
        return base

    def _evaluate_predicate(self, predicate: Predicate,
                            state: _RunState) -> tuple[bool, str]:
        value = self._resolve_ref(predicate.value, state)
        if predicate.operator == "exists":
            outcome = value is not _MISSING
            basis = {"operator": "exists", "present": outcome,
                     "value": value if outcome else None,
                     "step_id": predicate.value.step_id,
                     "parameter": predicate.value.name,
                     "path": list(predicate.value.path)}
            return outcome, _sha256(_canonical(basis))
        if value is _MISSING:
            raise _RunAbort("unknown", "predicate_input_unobserved")
        if predicate.operator == "truthy":
            outcome = bool(value)
        else:
            operand = json.loads(predicate.operand_json)
            if predicate.operator == "eq":
                outcome = self._json_equal(value, operand)
            elif predicate.operator == "ne":
                outcome = not self._json_equal(value, operand)
            elif predicate.operator == "contains":
                outcome = self._contains(value, operand)
            elif predicate.operator in {"lt", "lte", "gt", "gte"}:
                outcome = self._ordered_compare(predicate.operator, value, operand)
            else:
                raise _RunAbort("denied", "unsupported_predicate_operator")
        basis = {"operator": predicate.operator, "value": value,
                 "operand": json.loads(predicate.operand_json)
                 if predicate.operand_json is not None else None}
        return outcome, _sha256(_canonical(basis))

    def _contains(self, value: Any, operand: Any) -> bool:
        if isinstance(value, str) and isinstance(operand, str):
            return operand in value
        if isinstance(value, list):
            return any(self._json_equal(item, operand) for item in value)
        if isinstance(value, dict) and isinstance(operand, str):
            return operand in value
        raise _RunAbort("unknown", "contains_type_mismatch")

    @staticmethod
    def _ordered_compare(operator: str, left: Any, right: Any) -> bool:
        numbers = (type(left) in {int, float} and type(right) in {int, float}
                   and math.isfinite(left) and math.isfinite(right))
        strings = isinstance(left, str) and isinstance(right, str)
        if not (numbers or strings):
            raise _RunAbort("unknown", "ordered_predicate_type_mismatch")
        if operator == "lt":
            return left < right
        if operator == "lte":
            return left <= right
        if operator == "gt":
            return left > right
        return left >= right

    def _validate_observation(self, step: ToolCallStep, request_id: str,
                              result_hash: str, observation: VerifiedStepObservation) -> None:
        if not isinstance(observation, VerifiedStepObservation):
            raise PermissionError("tool result verifier returned no typed observation")
        if (observation.step_id != step.step_id or observation.request_id != request_id
                or observation.raw_result_sha256 != result_hash
                or observation.independent is not True
                or observation.verifier_id != self.result_verifier.verifier_id
                or observation.expected_fingerprint() != observation.observation_sha256):
            raise PermissionError("verified observation does not bind the exact tool result")

    def _validate_verdict(self, contract: SkillContract, run_id: str, goal_hash: str,
                          binding_hash: str,
                          verdict: SkillVerificationVerdict) -> None:
        if not isinstance(verdict, SkillVerificationVerdict):
            raise PermissionError("completion verifier returned no typed verdict")
        _require_digest(verdict.contract_sha256, "verdict contract hash")
        _require_digest(verdict.goal_sha256, "verdict goal hash")
        _require_digest(verdict.goal_skill_binding_sha256,
                        "verdict goal-skill binding hash")
        expected_claims = set(contract.verification.claim_ids)
        returned_claims = set(verdict.verified_claim_ids)
        if (verdict.run_id != run_id or verdict.contract_sha256 != contract.fingerprint()
                or verdict.goal_sha256 != goal_hash
                or verdict.goal_skill_binding_sha256 != binding_hash
                or verdict.verifier_id != contract.verification.verifier_id
                or verdict.verifier_id != self.completion_verifier.verifier_id
                or verdict.independent is not True
                or len(returned_claims) != len(verdict.verified_claim_ids)
                or not returned_claims <= expected_claims
                or len(verdict.evidence_refs) > MAX_EVIDENCE_REFS
                or any(not isinstance(ref, str) or not ref.strip() or len(ref) > 4096
                       for ref in verdict.evidence_refs)):
            raise PermissionError("completion verdict does not bind the exact run and verifier")
        if verdict.outcome == "verified" and returned_claims != expected_claims:
            raise PermissionError("verified verdict must cover every required claim")
        if verdict.outcome in {"verified", "refuted"} and not verdict.evidence_refs:
            raise PermissionError("supported or refuted verdicts require evidence references")
        if verdict.outcome not in {"verified", "refuted", "unknown"}:
            raise PermissionError("unsupported completion verdict")
