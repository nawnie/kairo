"""Declarative, bounded tool-skill contracts owned by Kairo.

This module describes candidate procedures; it does not execute them, issue
permits, or promote their evidence. A runtime must obtain a fresh Kairo
decision and a one-shot broker permit before any tool call.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import math
import re
from typing import Literal, TypeAlias


MAX_IDENTIFIER_LENGTH = 128
MAX_NESTING_DEPTH = 8
MAX_REPEAT_ITERATIONS = 16
MAX_TOOL_CALLS = 128
MAX_PLAN_NODES = 512
MAX_PARAMETERS = 128
MAX_TOOL_BINDINGS = 128
MAX_CLAIMS = 512
MAX_EVIDENCE_ITEMS = 4096
MAX_JSON_TEXT_BYTES = 1_000_000
MAX_CONTRACT_BYTES = 8_000_000
MAX_DESCRIPTION_LENGTH = 4096
_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")


def _identifier(value: str, label: str) -> None:
    if not isinstance(value, str) or len(value) > MAX_IDENTIFIER_LENGTH or not _ID_RE.fullmatch(value):
        raise ValueError(f"{label} must be a short stable identifier")


def _sha256(value: str, label: str) -> None:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise ValueError(f"{label} must be a lowercase SHA-256 digest")


def _finite_number(value: object) -> bool:
    if type(value) not in {int, float}:
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _parse_canonical_json(value: str, label: str) -> object:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be encoded as canonical JSON text")
    if len(value.encode("utf-8")) > MAX_JSON_TEXT_BYTES:
        raise ValueError(f"{label} exceeds the bounded JSON size")

    def reject_non_finite(token: str) -> object:
        raise ValueError(f"non-finite JSON value: {token}")

    try:
        parsed = json.loads(value, parse_constant=reject_non_finite)
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ValueError(f"{label} is not valid finite JSON") from exc
    try:
        encoded = _canonical_json(parsed)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{label} exceeds supported JSON complexity") from exc
    if encoded != value:
        raise ValueError(f"{label} must use canonical JSON encoding")
    return parsed


JsonType: TypeAlias = Literal["null", "boolean", "integer", "number", "string", "array", "object"]


def _matches_type(value: object, json_type: JsonType) -> bool:
    if json_type == "null":
        return value is None
    if json_type == "boolean":
        return type(value) is bool
    if json_type == "integer":
        return type(value) is int
    if json_type == "number":
        return type(value) in {int, float}
    if json_type == "string":
        return isinstance(value, str)
    if json_type == "array":
        return isinstance(value, list)
    if json_type == "object":
        return isinstance(value, dict)
    return False


@dataclass(frozen=True)
class SkillParameter:
    name: str
    json_type: JsonType
    required: bool = True
    default_json: str | None = None
    enum_json: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _identifier(self.name, "parameter name")
        if type(self.required) is not bool:
            raise ValueError("parameter required flag must be boolean")
        if self.json_type not in {"null", "boolean", "integer", "number", "string", "array", "object"}:
            raise ValueError("unsupported parameter JSON type")
        if self.default_json is not None:
            default = _parse_canonical_json(self.default_json, "parameter default")
            if self.required or not _matches_type(default, self.json_type):
                raise ValueError("a default must match an optional parameter's type")
        values = tuple(self.enum_json)
        object.__setattr__(self, "enum_json", values)
        for item in values:
            parsed = _parse_canonical_json(item, "parameter enum value")
            if not _matches_type(parsed, self.json_type):
                raise ValueError("parameter enum value does not match its JSON type")
        if len(values) != len(set(values)):
            raise ValueError("parameter enum values must be unique")


@dataclass(frozen=True)
class ToolBinding:
    """A tool name bound to the exact server identity and observed schema."""

    server_id: str
    tool_name: str
    server_identity_sha256: str
    tool_schema_sha256: str

    def __post_init__(self) -> None:
        _identifier(self.server_id, "server id")
        _identifier(self.tool_name, "tool name")
        _sha256(self.server_identity_sha256, "server identity hash")
        _sha256(self.tool_schema_sha256, "tool schema hash")


@dataclass(frozen=True)
class ValueRef:
    """A data reference; the language has no expression or code-evaluation node."""

    kind: Literal["parameter", "step_output"]
    name: str | None = None
    step_id: str | None = None
    path: tuple[str | int, ...] = ()

    def __post_init__(self) -> None:
        if isinstance(self.path, (str, bytes)):
            raise ValueError("value-reference path must be a tuple of keys")
        object.__setattr__(self, "path", tuple(self.path))
        if self.kind == "parameter":
            if self.name is None or self.step_id is not None:
                raise ValueError("parameter references require only a parameter name")
            _identifier(self.name, "parameter reference")
        elif self.kind == "step_output":
            if self.step_id is None or self.name is not None:
                raise ValueError("step-output references require only a step id")
            _identifier(self.step_id, "step-output reference")
        else:
            raise ValueError("unsupported value-reference kind")
        if any(not isinstance(part, str) and type(part) is not int for part in self.path):
            raise ValueError("value-reference paths contain only string or integer keys")


@dataclass(frozen=True)
class ArgumentBinding:
    name: str
    source: ValueRef | None = None
    literal_json: str | None = None

    def __post_init__(self) -> None:
        _identifier(self.name, "tool argument name")
        if (self.source is None) == (self.literal_json is None):
            raise ValueError("an argument must have exactly one value source")
        if self.source is not None and not isinstance(self.source, ValueRef):
            raise ValueError("argument source must be a typed value reference")
        if self.literal_json is not None:
            _parse_canonical_json(self.literal_json, "literal tool argument")


@dataclass(frozen=True)
class Predicate:
    value: ValueRef
    operator: Literal["exists", "truthy", "eq", "ne", "lt", "lte", "gt", "gte", "contains"]
    operand_json: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.value, ValueRef):
            raise ValueError("predicate requires a typed value reference")
        needs_operand = self.operator in {"eq", "ne", "lt", "lte", "gt", "gte", "contains"}
        if self.operator not in {"exists", "truthy", "eq", "ne", "lt", "lte", "gt", "gte", "contains"}:
            raise ValueError("unsupported predicate operator")
        if needs_operand != (self.operand_json is not None):
            raise ValueError("predicate operator has the wrong operand shape")
        if self.operand_json is not None:
            _parse_canonical_json(self.operand_json, "predicate operand")


@dataclass(frozen=True)
class ToolCallStep:
    step_id: str
    server_id: str
    tool_name: str
    arguments: tuple[ArgumentBinding, ...] = ()
    cost_units: int = 1
    max_duration_seconds: float = 30.0
    kind: Literal["tool_call"] = "tool_call"

    def __post_init__(self) -> None:
        if self.kind != "tool_call":
            raise ValueError("tool-call step kind is fixed")
        _identifier(self.step_id, "step id")
        _identifier(self.server_id, "server id")
        _identifier(self.tool_name, "tool name")
        object.__setattr__(self, "arguments", tuple(self.arguments))
        if any(not isinstance(arg, ArgumentBinding) for arg in self.arguments):
            raise ValueError("tool arguments must use typed argument bindings")
        if type(self.cost_units) is not int or self.cost_units < 1:
            raise ValueError("tool-call cost must be a positive integer")
        if (not _finite_number(self.max_duration_seconds)
                or self.max_duration_seconds <= 0):
            raise ValueError("tool-call cost and duration bounds must be positive")


@dataclass(frozen=True)
class BranchStep:
    step_id: str
    predicate: Predicate
    when_true: tuple[PlanStep, ...]
    when_false: tuple[PlanStep, ...]
    kind: Literal["branch"] = "branch"

    def __post_init__(self) -> None:
        if self.kind != "branch":
            raise ValueError("branch step kind is fixed")
        _identifier(self.step_id, "step id")
        if not isinstance(self.predicate, Predicate):
            raise ValueError("branch requires a typed predicate")
        object.__setattr__(self, "when_true", tuple(self.when_true))
        object.__setattr__(self, "when_false", tuple(self.when_false))
        if not self.when_true and not self.when_false:
            raise ValueError("a branch must contain at least one action path")


@dataclass(frozen=True)
class RepeatStep:
    step_id: str
    body: tuple[PlanStep, ...]
    continue_while: Predicate
    max_iterations: int
    on_limit: Literal["stop", "abort"] = "abort"
    kind: Literal["repeat"] = "repeat"

    def __post_init__(self) -> None:
        if self.kind != "repeat":
            raise ValueError("repeat step kind is fixed")
        _identifier(self.step_id, "step id")
        if not isinstance(self.continue_while, Predicate):
            raise ValueError("repeat requires a typed continuation predicate")
        object.__setattr__(self, "body", tuple(self.body))
        if not self.body:
            raise ValueError("a repeat body must not be empty")
        if type(self.max_iterations) is not int or not 1 <= self.max_iterations <= MAX_REPEAT_ITERATIONS:
            raise ValueError(f"max_iterations must be between 1 and {MAX_REPEAT_ITERATIONS}")
        if self.on_limit not in {"stop", "abort"}:
            raise ValueError("repeat limit behavior must be stop or abort")


@dataclass(frozen=True)
class StopStep:
    step_id: str
    reason_code: str
    kind: Literal["stop"] = "stop"

    def __post_init__(self) -> None:
        if self.kind != "stop":
            raise ValueError("stop step kind is fixed")
        _identifier(self.step_id, "step id")
        _identifier(self.reason_code, "stop reason")


@dataclass(frozen=True)
class AbortStep:
    step_id: str
    reason_code: str
    kind: Literal["abort"] = "abort"

    def __post_init__(self) -> None:
        if self.kind != "abort":
            raise ValueError("abort step kind is fixed")
        _identifier(self.step_id, "step id")
        _identifier(self.reason_code, "abort reason")


PlanStep: TypeAlias = ToolCallStep | BranchStep | RepeatStep | StopStep | AbortStep


@dataclass(frozen=True)
class SkillEvidence:
    trace_id: str
    outcome: Literal["success", "failure", "counterexample", "independent_verification"]
    trace_sha256: str
    source_sha256: str

    def __post_init__(self) -> None:
        _identifier(self.trace_id, "trace id")
        if self.outcome not in {"success", "failure", "counterexample", "independent_verification"}:
            raise ValueError("unsupported skill evidence outcome")
        _sha256(self.trace_sha256, "trace hash")
        _sha256(self.source_sha256, "source hash")


@dataclass(frozen=True)
class KnowledgeClaim:
    claim_id: str
    statement: str
    predicate: Predicate
    state: Literal["unknown", "uncertain", "supported", "refuted"] = "unknown"
    support_trace_ids: tuple[str, ...] = ()
    counterexample_trace_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _identifier(self.claim_id, "claim id")
        if (not isinstance(self.statement, str) or not self.statement.strip()
                or len(self.statement) > MAX_DESCRIPTION_LENGTH):
            raise ValueError("claim statement is required")
        if not isinstance(self.predicate, Predicate):
            raise ValueError("knowledge claims require a typed observable predicate")
        object.__setattr__(self, "support_trace_ids", tuple(self.support_trace_ids))
        object.__setattr__(self, "counterexample_trace_ids", tuple(self.counterexample_trace_ids))
        if self.state == "supported" and not self.support_trace_ids:
            raise ValueError("supported claims require supporting traces")
        if self.state == "refuted" and not self.counterexample_trace_ids:
            raise ValueError("refuted claims require counterexample traces")
        if self.state not in {"unknown", "uncertain", "supported", "refuted"}:
            raise ValueError("unsupported knowledge state")


@dataclass(frozen=True)
class SkillOrigin:
    kind: Literal["authored", "observed_replay", "experience_derived"]
    source_refs: tuple[str, ...]
    source_trace_ids: tuple[str, ...] = ()
    learner_source_sha256: str | None = None
    run_id: str | None = None
    evaluator_truth_included: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_refs", tuple(self.source_refs))
        object.__setattr__(self, "source_trace_ids", tuple(self.source_trace_ids))
        if not self.source_refs:
            raise ValueError("skill origin requires source references")
        if self.evaluator_truth_included:
            raise ValueError("evaluator-private truth cannot be skill-learning input")
        if self.kind == "experience_derived":
            if not self.source_trace_ids or not self.run_id or not self.learner_source_sha256:
                raise ValueError("experience-derived origin requires traces, run id, and learner hash")
            _identifier(self.run_id, "learning run id")
            _sha256(self.learner_source_sha256, "learner source hash")
        elif self.kind == "observed_replay":
            if not self.source_trace_ids:
                raise ValueError("observed replay origin requires source traces")
            if self.learner_source_sha256 is not None or self.run_id is not None:
                raise ValueError("replay origin cannot claim a learner run")
        elif self.kind == "authored":
            if self.learner_source_sha256 is not None or self.run_id is not None:
                raise ValueError("authored origin cannot claim a learner run")
        else:
            raise ValueError("unsupported skill origin")
        for ref in (*self.source_refs, *self.source_trace_ids):
            if not isinstance(ref, str) or not ref.strip() or len(ref) > MAX_DESCRIPTION_LENGTH:
                raise ValueError("origin references must be nonempty strings")


@dataclass(frozen=True)
class CostBudget:
    max_tool_calls: int
    max_cost_units: int
    cost_unit_name: str
    max_duration_seconds: float

    def __post_init__(self) -> None:
        if type(self.max_tool_calls) is not int or not 1 <= self.max_tool_calls <= MAX_TOOL_CALLS:
            raise ValueError(f"max_tool_calls must be between 1 and {MAX_TOOL_CALLS}")
        if type(self.max_cost_units) is not int or self.max_cost_units < 1:
            raise ValueError("max_cost_units must be a positive integer")
        _identifier(self.cost_unit_name, "cost unit name")
        if (not _finite_number(self.max_duration_seconds)
                or self.max_duration_seconds <= 0):
            raise ValueError("max_duration_seconds must be finite and positive")


@dataclass(frozen=True)
class IndependentVerification:
    verifier_id: str
    claim_ids: tuple[str, ...]
    verification_trace_ids: tuple[str, ...] = ()
    required: bool = True
    independent: bool = True

    def __post_init__(self) -> None:
        _identifier(self.verifier_id, "independent verifier id")
        object.__setattr__(self, "claim_ids", tuple(self.claim_ids))
        object.__setattr__(self, "verification_trace_ids", tuple(self.verification_trace_ids))
        if type(self.required) is not bool or type(self.independent) is not bool:
            raise ValueError("verification flags must be boolean")
        if not self.required or not self.independent:
            raise ValueError("skill acceptance requires an independent verifier")
        if not self.claim_ids:
            raise ValueError("verification must name at least one claim")
        for claim_id in self.claim_ids:
            _identifier(claim_id, "verification claim id")
        for trace_id in self.verification_trace_ids:
            _identifier(trace_id, "verification trace id")


@dataclass(frozen=True)
class _Usage:
    available_outputs: frozenset[str]
    tool_calls: int
    cost_units: int
    duration_seconds: float


def _validate_ref(ref: ValueRef, parameters: set[str], outputs: set[str]) -> None:
    if ref.kind == "parameter" and ref.name not in parameters:
        raise ValueError(f"unknown skill parameter: {ref.name}")
    if ref.kind == "step_output" and ref.step_id not in outputs:
        raise ValueError(f"step output is not available yet: {ref.step_id}")


def _contains_terminal(steps: tuple[PlanStep, ...]) -> bool:
    pending = list(steps)
    visited = 0
    while pending:
        step = pending.pop()
        visited += 1
        if visited > MAX_PLAN_NODES:
            raise ValueError(f"skill plan exceeds {MAX_PLAN_NODES} nodes")
        if isinstance(step, (StopStep, AbortStep)):
            return True
        if isinstance(step, BranchStep):
            pending.extend(step.when_true)
            pending.extend(step.when_false)
        elif isinstance(step, RepeatStep):
            pending.extend(step.body)
    return False


def _validate_steps(
    steps: tuple[PlanStep, ...], parameters: set[str], bindings: set[tuple[str, str]],
    incoming: set[str], seen: set[str], depth: int,
) -> _Usage:
    if depth > MAX_NESTING_DEPTH:
        raise ValueError(f"skill plan nesting exceeds {MAX_NESTING_DEPTH}")
    available = set(incoming)
    calls = cost = 0
    duration = 0.0
    for position, step in enumerate(steps):
        if len(seen) >= MAX_PLAN_NODES:
            raise ValueError(f"skill plan exceeds {MAX_PLAN_NODES} nodes")
        if not isinstance(step, (ToolCallStep, BranchStep, RepeatStep, StopStep, AbortStep)):
            raise ValueError(f"unsupported plan step: {type(step).__name__}")
        if isinstance(step, (StopStep, AbortStep)) and position != len(steps) - 1:
            raise ValueError("stop and abort steps must end their control-flow path")
        if step.step_id in seen:
            raise ValueError(f"duplicate step id: {step.step_id}")
        seen.add(step.step_id)
        if isinstance(step, ToolCallStep):
            if (step.server_id, step.tool_name) not in bindings:
                raise ValueError("tool call is missing an exact bound server/tool identity")
            arg_names = [arg.name for arg in step.arguments]
            if len(arg_names) != len(set(arg_names)):
                raise ValueError("tool argument names must be unique")
            for arg in step.arguments:
                if arg.source is not None:
                    _validate_ref(arg.source, parameters, available)
            available.add(step.step_id)
            calls += 1
            cost += step.cost_units
            duration += step.max_duration_seconds
        elif isinstance(step, BranchStep):
            if (_contains_terminal(step.when_true) or _contains_terminal(step.when_false)) \
                    and position != len(steps) - 1:
                raise ValueError("a conditional stop/abort must end the enclosing control-flow path")
            _validate_ref(step.predicate.value, parameters, available)
            yes = _validate_steps(step.when_true, parameters, bindings, set(available), seen, depth + 1)
            no = _validate_steps(step.when_false, parameters, bindings, set(available), seen, depth + 1)
            available = set(yes.available_outputs & no.available_outputs)
            calls += max(yes.tool_calls, no.tool_calls)
            cost += max(yes.cost_units, no.cost_units)
            duration += max(yes.duration_seconds, no.duration_seconds)
        elif isinstance(step, RepeatStep):
            if _contains_terminal(step.body):
                raise ValueError("repeat bodies must return to the bounded loop; use on_limit to stop or abort")
            body = _validate_steps(step.body, parameters, bindings, set(available), seen, depth + 1)
            _validate_ref(step.continue_while.value, parameters, set(body.available_outputs))
            available = set(body.available_outputs)
            calls += body.tool_calls * step.max_iterations
            cost += body.cost_units * step.max_iterations
            duration += body.duration_seconds * step.max_iterations
        elif not isinstance(step, (StopStep, AbortStep)):
            raise ValueError(f"unsupported plan step: {type(step).__name__}")
    return _Usage(frozenset(available), calls, cost, duration)


@dataclass(frozen=True)
class SkillContract:
    """A candidate procedure with provenance and bounded, typed control flow."""

    skill_id: str
    version: str
    parameters: tuple[SkillParameter, ...]
    preconditions: tuple[KnowledgeClaim, ...]
    tool_bindings: tuple[ToolBinding, ...]
    steps: tuple[PlanStep, ...]
    effects: tuple[KnowledgeClaim, ...]
    non_effects: tuple[KnowledgeClaim, ...]
    protected_state: tuple[str, ...]
    allowed_side_effects: tuple[str, ...]
    cost_budget: CostBudget
    verification: IndependentVerification
    evidence: tuple[SkillEvidence, ...]
    origin: SkillOrigin
    schema_version: Literal["kairo.skill_contract.v1"] = "kairo.skill_contract.v1"
    execution_authority: Literal["kairo_decision_and_permit_required"] = "kairo_decision_and_permit_required"

    def __post_init__(self) -> None:
        _identifier(self.skill_id, "skill id")
        _identifier(self.version, "skill version")
        if self.schema_version != "kairo.skill_contract.v1":
            raise ValueError("unsupported skill-contract schema")
        if self.execution_authority != "kairo_decision_and_permit_required":
            raise ValueError("skill contracts cannot grant execution authority")
        for name in ("parameters", "preconditions", "tool_bindings", "steps", "effects",
                     "non_effects", "protected_state", "allowed_side_effects", "evidence"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        typed_fields = (
            ("parameters", self.parameters, SkillParameter),
            ("preconditions", self.preconditions, KnowledgeClaim),
            ("tool_bindings", self.tool_bindings, ToolBinding),
            ("effects", self.effects, KnowledgeClaim),
            ("non_effects", self.non_effects, KnowledgeClaim),
            ("evidence", self.evidence, SkillEvidence),
        )
        for name, values, expected_type in typed_fields:
            if any(not isinstance(value, expected_type) for value in values):
                raise ValueError(f"{name} must contain {expected_type.__name__} values")
        if not isinstance(self.cost_budget, CostBudget):
            raise ValueError("skill requires a typed cost budget")
        if not isinstance(self.verification, IndependentVerification):
            raise ValueError("skill requires an independent verification policy")
        if not isinstance(self.origin, SkillOrigin):
            raise ValueError("skill requires typed origin metadata")
        for name, items in (("protected_state", self.protected_state),
                            ("allowed_side_effects", self.allowed_side_effects)):
            if any(not isinstance(item, str) or not item.strip()
                   or len(item) > MAX_DESCRIPTION_LENGTH for item in items):
                raise ValueError(f"{name} entries must be nonempty descriptions")
        if not self.effects or not self.non_effects:
            raise ValueError("the contract must state at least one effect and one non-effect claim")
        parameter_names = [item.name for item in self.parameters]
        if len(parameter_names) != len(set(parameter_names)):
            raise ValueError("skill parameter names must be unique")
        if len(parameter_names) > MAX_PARAMETERS:
            raise ValueError(f"skill exceeds {MAX_PARAMETERS} parameters")
        binding_names = [(item.server_id, item.tool_name) for item in self.tool_bindings]
        if not binding_names or len(binding_names) != len(set(binding_names)):
            raise ValueError("tool bindings must be nonempty and unique")
        if len(binding_names) > MAX_TOOL_BINDINGS:
            raise ValueError(f"skill exceeds {MAX_TOOL_BINDINGS} tool bindings")
        trace_ids = [item.trace_id for item in self.evidence]
        if len(trace_ids) > MAX_EVIDENCE_ITEMS:
            raise ValueError(f"skill exceeds {MAX_EVIDENCE_ITEMS} evidence records")
        if len(trace_ids) != len(set(trace_ids)):
            raise ValueError("evidence trace ids must be unique")
        claims = (*self.preconditions, *self.effects, *self.non_effects)
        if len(claims) > MAX_CLAIMS:
            raise ValueError(f"skill exceeds {MAX_CLAIMS} claims")
        claim_ids = [item.claim_id for item in claims]
        if len(claim_ids) != len(set(claim_ids)):
            raise ValueError("claim ids must be unique across the contract")
        evidence_by_id = {item.trace_id: item for item in self.evidence}
        for claim in claims:
            if not set(claim.support_trace_ids + claim.counterexample_trace_ids) <= evidence_by_id.keys():
                raise ValueError(f"claim {claim.claim_id} references missing evidence")
            if any(evidence_by_id[ref].outcome not in {"success", "independent_verification"}
                   for ref in claim.support_trace_ids):
                raise ValueError("supporting claims must reference successful or verified traces")
            if any(evidence_by_id[ref].outcome not in {"failure", "counterexample"}
                   for ref in claim.counterexample_trace_ids):
                raise ValueError("counterexamples must reference failed or counterexample traces")
        for claim in self.preconditions:
            ref = claim.predicate.value
            if ref.kind != "parameter":
                raise ValueError("precondition predicates must use Kairo-supplied typed inputs")
            if ref.name not in parameter_names:
                raise ValueError(f"precondition {claim.claim_id} references an unknown parameter")
        if not set(self.verification.claim_ids) <= set(claim_ids):
            raise ValueError("verification references an unknown claim")
        outcome_claim_ids = {claim.claim_id for claim in (*self.effects, *self.non_effects)}
        if not outcome_claim_ids <= set(self.verification.claim_ids):
            raise ValueError("independent verification must cover every effect and non-effect claim")
        for trace_id in self.verification.verification_trace_ids:
            if trace_id not in evidence_by_id or evidence_by_id[trace_id].outcome != "independent_verification":
                raise ValueError("verification results require independent-verification evidence")
        if not set(self.origin.source_trace_ids) <= evidence_by_id.keys():
            raise ValueError("skill origin references missing source traces")
        usage = _validate_steps(
            self.steps, set(parameter_names), set(binding_names), set(), set(), 0)
        if not self.steps:
            raise ValueError("skill contract requires a nonempty procedure")
        if usage.tool_calls > self.cost_budget.max_tool_calls:
            raise ValueError("worst-case tool calls exceed the declared budget")
        if usage.cost_units > self.cost_budget.max_cost_units:
            raise ValueError("worst-case cost exceeds the declared budget")
        if usage.duration_seconds > self.cost_budget.max_duration_seconds:
            raise ValueError("worst-case duration exceeds the declared budget")
        for claim in (*self.effects, *self.non_effects):
            ref = claim.predicate.value
            if ref.kind == "parameter":
                if ref.name not in parameter_names:
                    raise ValueError(f"claim {claim.claim_id} references an unknown parameter")
            elif ref.step_id not in usage.available_outputs:
                raise ValueError(f"claim {claim.claim_id} requires an output not produced on every path")

    def canonical_json(self) -> str:
        """Return stable data-only serialization for identity and provenance."""
        payload = _canonical_json(asdict(self))
        if len(payload.encode("utf-8")) > MAX_CONTRACT_BYTES:
            raise ValueError("skill contract exceeds the bounded canonical JSON size")
        return payload

    def fingerprint(self) -> str:
        return sha256(self.canonical_json().encode("utf-8")).hexdigest()

    @classmethod
    def from_json(cls, payload: str) -> SkillContract:
        """Decode only this exact canonical schema and re-run every constructor check."""
        return skill_contract_from_json(payload)


def _require_object(value: object, fields: set[str], label: str) -> dict[str, object]:
    if type(value) is not dict:
        raise ValueError(f"{label} must be a JSON object")
    if set(value) != fields:
        missing = fields - set(value)
        extra = set(value) - fields
        raise ValueError(f"{label} fields differ from schema; missing={sorted(missing)}, extra={sorted(extra)}")
    if any(not isinstance(key, str) for key in value):
        raise ValueError(f"{label} keys must be strings")
    return value


def _require_string(value: object, label: str, *, optional: bool = False) -> str | None:
    if optional and value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    return value


def _require_bool(value: object, label: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{label} must be boolean")
    return value


def _require_int(value: object, label: str) -> int:
    if type(value) is not int:
        raise ValueError(f"{label} must be an integer")
    return value


def _require_number(value: object, label: str) -> int | float:
    if not _finite_number(value):
        raise ValueError(f"{label} must be a finite number")
    return value


def _require_array(value: object, label: str) -> list[object]:
    if type(value) is not list:
        raise ValueError(f"{label} must be a JSON array")
    return value


def _string_tuple(value: object, label: str) -> tuple[str, ...]:
    items = _require_array(value, label)
    if any(not isinstance(item, str) for item in items):
        raise ValueError(f"{label} entries must be strings")
    return tuple(items)


def _decode_value_ref(value: object) -> ValueRef:
    item = _require_object(value, {"kind", "name", "step_id", "path"}, "value reference")
    path = _require_array(item["path"], "value-reference path")
    if any(not isinstance(part, str) and type(part) is not int for part in path):
        raise ValueError("value-reference path entries must be strings or integers")
    return ValueRef(
        kind=_require_string(item["kind"], "value-reference kind"),
        name=_require_string(item["name"], "value-reference name", optional=True),
        step_id=_require_string(item["step_id"], "value-reference step id", optional=True),
        path=tuple(path),
    )


def _decode_predicate(value: object) -> Predicate:
    item = _require_object(value, {"value", "operator", "operand_json"}, "predicate")
    return Predicate(
        value=_decode_value_ref(item["value"]),
        operator=_require_string(item["operator"], "predicate operator"),
        operand_json=_require_string(item["operand_json"], "predicate operand", optional=True),
    )


def _decode_argument(value: object) -> ArgumentBinding:
    item = _require_object(value, {"name", "source", "literal_json"}, "argument binding")
    source = None if item["source"] is None else _decode_value_ref(item["source"])
    return ArgumentBinding(
        name=_require_string(item["name"], "argument name"),
        source=source,
        literal_json=_require_string(item["literal_json"], "argument literal", optional=True),
    )


def _decode_step(value: object, depth: int = 0) -> PlanStep:
    if depth > MAX_NESTING_DEPTH:
        raise ValueError(f"skill plan nesting exceeds {MAX_NESTING_DEPTH}")
    if type(value) is not dict or not isinstance(value.get("kind"), str):
        raise ValueError("plan step must be a tagged JSON object")
    kind = value["kind"]
    if kind == "tool_call":
        item = _require_object(value, {
            "step_id", "server_id", "tool_name", "arguments", "cost_units",
            "max_duration_seconds", "kind",
        }, "tool-call step")
        arguments = tuple(_decode_argument(arg) for arg in _require_array(item["arguments"], "tool arguments"))
        return ToolCallStep(
            step_id=_require_string(item["step_id"], "step id"),
            server_id=_require_string(item["server_id"], "server id"),
            tool_name=_require_string(item["tool_name"], "tool name"),
            arguments=arguments,
            cost_units=_require_int(item["cost_units"], "tool-call cost"),
            max_duration_seconds=_require_number(item["max_duration_seconds"], "tool-call duration"),
            kind="tool_call",
        )
    if kind == "branch":
        item = _require_object(value, {
            "step_id", "predicate", "when_true", "when_false", "kind",
        }, "branch step")
        return BranchStep(
            step_id=_require_string(item["step_id"], "step id"),
            predicate=_decode_predicate(item["predicate"]),
            when_true=tuple(_decode_step(child, depth + 1)
                            for child in _require_array(item["when_true"], "true branch")),
            when_false=tuple(_decode_step(child, depth + 1)
                             for child in _require_array(item["when_false"], "false branch")),
            kind="branch",
        )
    if kind == "repeat":
        item = _require_object(value, {
            "step_id", "body", "continue_while", "max_iterations", "on_limit", "kind",
        }, "repeat step")
        return RepeatStep(
            step_id=_require_string(item["step_id"], "step id"),
            body=tuple(_decode_step(child, depth + 1)
                       for child in _require_array(item["body"], "repeat body")),
            continue_while=_decode_predicate(item["continue_while"]),
            max_iterations=_require_int(item["max_iterations"], "repeat count"),
            on_limit=_require_string(item["on_limit"], "repeat limit behavior"),
            kind="repeat",
        )
    if kind == "stop":
        item = _require_object(value, {"step_id", "reason_code", "kind"}, "stop step")
        return StopStep(
            step_id=_require_string(item["step_id"], "step id"),
            reason_code=_require_string(item["reason_code"], "stop reason"),
            kind="stop",
        )
    if kind == "abort":
        item = _require_object(value, {"step_id", "reason_code", "kind"}, "abort step")
        return AbortStep(
            step_id=_require_string(item["step_id"], "step id"),
            reason_code=_require_string(item["reason_code"], "abort reason"),
            kind="abort",
        )
    raise ValueError(f"unsupported plan-step kind: {kind}")


def _decode_claim(value: object) -> KnowledgeClaim:
    item = _require_object(value, {
        "claim_id", "statement", "predicate", "state", "support_trace_ids",
        "counterexample_trace_ids",
    }, "knowledge claim")
    return KnowledgeClaim(
        claim_id=_require_string(item["claim_id"], "claim id"),
        statement=_require_string(item["statement"], "claim statement"),
        predicate=_decode_predicate(item["predicate"]),
        state=_require_string(item["state"], "knowledge state"),
        support_trace_ids=_string_tuple(item["support_trace_ids"], "support trace ids"),
        counterexample_trace_ids=_string_tuple(item["counterexample_trace_ids"], "counterexample trace ids"),
    )


def skill_contract_from_json(payload: str) -> SkillContract:
    """Strictly decode a canonical serialized contract; unknown fields fail closed."""
    if not isinstance(payload, str):
        raise ValueError("skill contract payload must be text")
    if len(payload.encode("utf-8")) > MAX_CONTRACT_BYTES:
        raise ValueError("skill contract payload exceeds the bounded size")

    def reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
        decoded: dict[str, object] = {}
        for key, value in pairs:
            if key in decoded:
                raise ValueError(f"duplicate JSON field: {key}")
            decoded[key] = value
        return decoded

    def reject_non_finite(token: str) -> object:
        raise ValueError(f"non-finite JSON value: {token}")

    try:
        raw = json.loads(payload, object_pairs_hook=reject_duplicate_keys,
                         parse_constant=reject_non_finite)
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ValueError("skill contract is not valid finite JSON") from exc
    try:
        if _canonical_json(raw) != payload:
            raise ValueError("skill contract must use canonical JSON encoding")
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("skill contract exceeds supported JSON complexity") from exc

    root = _require_object(raw, {
        "skill_id", "version", "parameters", "preconditions", "tool_bindings",
        "steps", "effects", "non_effects", "protected_state", "allowed_side_effects",
        "cost_budget", "verification", "evidence", "origin", "schema_version",
        "execution_authority",
    }, "skill contract")
    parameters = tuple(
        SkillParameter(
            name=_require_string(item["name"], "parameter name"),
            json_type=_require_string(item["json_type"], "parameter JSON type"),
            required=_require_bool(item["required"], "parameter required flag"),
            default_json=_require_string(item["default_json"], "parameter default", optional=True),
            enum_json=_string_tuple(item["enum_json"], "parameter enum values"),
        )
        for item in (_require_object(row, {
            "name", "json_type", "required", "default_json", "enum_json",
        }, "skill parameter") for row in _require_array(root["parameters"], "parameters"))
    )
    preconditions = tuple(_decode_claim(row) for row in _require_array(root["preconditions"], "preconditions"))
    bindings = tuple(
        ToolBinding(
            server_id=_require_string(item["server_id"], "server id"),
            tool_name=_require_string(item["tool_name"], "tool name"),
            server_identity_sha256=_require_string(item["server_identity_sha256"], "server hash"),
            tool_schema_sha256=_require_string(item["tool_schema_sha256"], "tool schema hash"),
        )
        for item in (_require_object(row, {
            "server_id", "tool_name", "server_identity_sha256", "tool_schema_sha256",
        }, "tool binding") for row in _require_array(root["tool_bindings"], "tool bindings"))
    )
    steps = tuple(_decode_step(row) for row in _require_array(root["steps"], "steps"))
    effects = tuple(_decode_claim(row) for row in _require_array(root["effects"], "effects"))
    non_effects = tuple(_decode_claim(row) for row in _require_array(root["non_effects"], "non-effects"))
    budget_item = _require_object(root["cost_budget"], {
        "max_tool_calls", "max_cost_units", "cost_unit_name", "max_duration_seconds",
    }, "cost budget")
    budget = CostBudget(
        max_tool_calls=_require_int(budget_item["max_tool_calls"], "maximum tool calls"),
        max_cost_units=_require_int(budget_item["max_cost_units"], "maximum cost units"),
        cost_unit_name=_require_string(budget_item["cost_unit_name"], "cost unit name"),
        max_duration_seconds=_require_number(budget_item["max_duration_seconds"], "maximum duration"),
    )
    verification_item = _require_object(root["verification"], {
        "verifier_id", "claim_ids", "verification_trace_ids", "required", "independent",
    }, "independent verification")
    verification = IndependentVerification(
        verifier_id=_require_string(verification_item["verifier_id"], "verifier id"),
        claim_ids=_string_tuple(verification_item["claim_ids"], "verification claim ids"),
        verification_trace_ids=_string_tuple(
            verification_item["verification_trace_ids"], "verification trace ids"),
        required=_require_bool(verification_item["required"], "verification required flag"),
        independent=_require_bool(verification_item["independent"], "independent-verifier flag"),
    )
    evidence = tuple(
        SkillEvidence(
            trace_id=_require_string(item["trace_id"], "trace id"),
            outcome=_require_string(item["outcome"], "trace outcome"),
            trace_sha256=_require_string(item["trace_sha256"], "trace hash"),
            source_sha256=_require_string(item["source_sha256"], "source hash"),
        )
        for item in (_require_object(row, {
            "trace_id", "outcome", "trace_sha256", "source_sha256",
        }, "skill evidence") for row in _require_array(root["evidence"], "evidence"))
    )
    origin_item = _require_object(root["origin"], {
        "kind", "source_refs", "source_trace_ids", "learner_source_sha256",
        "run_id", "evaluator_truth_included",
    }, "skill origin")
    origin = SkillOrigin(
        kind=_require_string(origin_item["kind"], "origin kind"),
        source_refs=_string_tuple(origin_item["source_refs"], "origin source references"),
        source_trace_ids=_string_tuple(origin_item["source_trace_ids"], "origin trace references"),
        learner_source_sha256=_require_string(
            origin_item["learner_source_sha256"], "learner source hash", optional=True),
        run_id=_require_string(origin_item["run_id"], "learning run id", optional=True),
        evaluator_truth_included=_require_bool(
            origin_item["evaluator_truth_included"], "evaluator-truth flag"),
    )
    contract = SkillContract(
        skill_id=_require_string(root["skill_id"], "skill id"),
        version=_require_string(root["version"], "skill version"),
        parameters=parameters,
        preconditions=preconditions,
        tool_bindings=bindings,
        steps=steps,
        effects=effects,
        non_effects=non_effects,
        protected_state=_string_tuple(root["protected_state"], "protected state"),
        allowed_side_effects=_string_tuple(root["allowed_side_effects"], "allowed side effects"),
        cost_budget=budget,
        verification=verification,
        evidence=evidence,
        origin=origin,
        schema_version=_require_string(root["schema_version"], "schema version"),
        execution_authority=_require_string(root["execution_authority"], "execution authority"),
    )
    if contract.canonical_json() != payload:
        raise ValueError("decoded contract does not round-trip to its canonical source")
    return contract
