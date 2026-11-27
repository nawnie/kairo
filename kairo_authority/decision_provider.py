"""Kairo's own deterministic decision authority for skill steps.

What this file does, in plain terms:

``KairoDecisionProvider`` is the concrete implementation of the
``KairoSkillDecisionAuthority`` protocol that ``SkillExecutor`` has always
expected but never had. For every tool step a skill wants to run, it answers
ALLOW (with a signed v3 receipt), DENY, or ABSTAIN, using only Kairo-owned
state and fixed rules:

1. the run must be one Kairo started, still open, and its logs intact;
2. the request id must be new for this run (no replays);
3. goal, contract, goal-skill binding, and observation fingerprints must equal
   Kairo's pinned and current values (no stale context);
4. the goal-skill binding must still pass ``validate_for()`` against the
   active goal and the exact contract;
5. the goal must have no unresolved ambiguity (otherwise ABSTAIN: ask first);
6. the contract must not declare or be evidenced to cause a forbidden change,
   break a preservation constraint, or carry effects nobody asked for;
7. the step must be one exact tool-call step of the contract, on an MCP server
   and tool that Kairo registered, with the bound server identity;
8. the exact arguments must equal what Kairo itself resolves from the pinned
   parameters and its own verified observation log;
9. every contract precondition must evaluate true on Kairo's pinned inputs;
10. the action, cost, and time budgets (the stricter of goal and contract)
    must not be exhausted.

Only after all checks pass does it write the decision basis to the run's
decision ledger and ask key custody to sign. DENY and ABSTAIN are never
signed; they are raised as ``PermissionError`` subclasses (which the existing
executor already turns into a "denied" run) and also kept as structured
records.

There is NO language model anywhere in this decision path. A model (Qwen or
any other) may only submit an ``AdvisoryStepProposal``; Kairo evaluates it
with the same rules, never signs it, never spends budget on it, and treats
its free-text rationale as an opaque hash.

User-selected security level (``security_profile.SecurityProfile``): the
receipt lifetime, whether unrequested effects are refused, whether an unclear
goal stops the decision, and when budget is charged all come from the profile
the user chose. With no profile the provider behaves exactly as the
``standard`` level. Every decision basis records the profile name and
fingerprint so audits show which level was in force.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
import re
import threading
import time
import unicodedata
from typing import Any, Callable, Literal, Mapping
from uuid import uuid4

from kairo_assistant.goal_skill_binding import KairoGoalSkillBinding
from kairo_assistant.mcp_decision import MAX_RECEIPT_TTL_SECONDS, KairoDecisionReceipt
from kairo_assistant.mcp_gateway import McpToolBroker
from kairo_assistant.skill_contract import (
    BranchStep,
    Predicate,
    RepeatStep,
    SkillContract,
    ToolCallStep,
    ValueRef,
)
from kairo_assistant.skill_executor import VerifiedStepObservation
from kairo_assistant.task_goal import KairoTaskGoal

from .custody import KairoKeyCustody
from .run_store import KairoRunStore, RunLogTamperedError, RunSnapshot, RunStateError
from .security_profile import SecurityProfile, build_profile


# ---------------------------------------------------------------------------
# Section: policy identity, outcome vocabulary, and error types
# ---------------------------------------------------------------------------

POLICY_VERSION = "kairo.authority.decision-policy.v1"
RECORD_SCHEMA = "kairo.authority.decision-record.v1"
DecisionOutcome = Literal["allow", "deny", "abstain"]
_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
_MISSING = object()
# Leading words that turn a forbidden-change statement into the action itself
# ("Do not publish X" forbids the effect "publish X"). Text-level only: this
# does not understand meaning, it only catches the literal declared effect.
_NEGATION_PREFIXES = ("do not ", "don't ", "never ", "must not ", "should not ", "no ")


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _sha256_json(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _normalized_text(value: str) -> str:
    # Same normalization as goal_skill_binding: NFC, collapse spaces, casefold.
    return " ".join(unicodedata.normalize("NFC", value).split()).casefold()


@dataclass(frozen=True)
class KairoDecisionRecord:
    """Structured, reviewable outcome of one Kairo decision (signed or not)."""

    decision_id: str
    run_id: str
    request_id: str
    step_id: str
    outcome: DecisionOutcome
    reason_code: str
    detail: str
    basis_sha256: str
    source: Literal["kairo_executor", "advisory_proposal"]
    signed: bool
    receipt_sha256: str | None
    decided_at: float
    policy_version: str = POLICY_VERSION
    schema: str = RECORD_SCHEMA

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class KairoDecisionDenied(PermissionError):
    """Kairo decided this step must not run. Carries the structured record."""

    def __init__(self, record: KairoDecisionRecord) -> None:
        super().__init__(f"Kairo denied step {record.step_id}: {record.reason_code}")
        self.record = record


class KairoDecisionAbstained(PermissionError):
    """Kairo refused to decide (missing input, ambiguity, or broken logs)."""

    def __init__(self, record: KairoDecisionRecord) -> None:
        super().__init__(f"Kairo abstained on step {record.step_id}: {record.reason_code}")
        self.record = record


class KairoRunRefused(PermissionError):
    """Kairo would not start a run (bad binding, reused run id, wrong types)."""


class _Verdict(Exception):
    """Internal control flow: the first failed rule stops evaluation."""

    def __init__(self, outcome: DecisionOutcome, reason_code: str, detail: str) -> None:
        super().__init__(reason_code)
        self.outcome = outcome
        self.reason_code = reason_code
        self.detail = detail


def _deny(reason_code: str, detail: str) -> _Verdict:
    return _Verdict("deny", reason_code, detail)


def _abstain(reason_code: str, detail: str) -> _Verdict:
    return _Verdict("abstain", reason_code, detail)


# ---------------------------------------------------------------------------
# Section: typed advisory proposals (the ONLY way model output enters)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AdvisoryStepProposal:
    """A model's suggestion for one step. It carries no authority at all.

    ``rationale`` is untrusted free text. Kairo hashes it for the audit trail
    and never parses, executes, or follows it.
    """

    proposer_id: str
    run_id: str
    step_id: str
    arguments: Mapping[str, Any]
    rationale: str = ""
    source: Literal["advisory_model"] = "advisory_model"
    execution_authority: Literal["none"] = "none"

    def __post_init__(self) -> None:
        for label, value in (("proposer id", self.proposer_id), ("run id", self.run_id),
                             ("step id", self.step_id)):
            if not isinstance(value, str) or _ID_RE.fullmatch(value) is None:
                raise ValueError(f"advisory proposal {label} must be a stable identifier")
        if self.source != "advisory_model" or self.execution_authority != "none":
            raise ValueError("advisory proposals cannot claim any execution authority")
        if not isinstance(self.arguments, Mapping):
            raise ValueError("advisory proposal arguments must be a mapping")
        if not isinstance(self.rationale, str) or len(self.rationale) > 65_536:
            raise ValueError("advisory proposal rationale must be bounded text")
        # Freeze a JSON copy so later mutation by the proposer changes nothing.
        object.__setattr__(self, "arguments", json.loads(_canonical(dict(self.arguments))))


# ---------------------------------------------------------------------------
# Section: what Kairo knows about each registered MCP server and each run
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RegisteredMcpPolicy:
    """The exact MCP server identity and local policy Kairo is willing to sign for."""

    server_id: str
    server_identity_sha256: str
    policy_sha256: str
    allowed_tools: frozenset[str]


@dataclass
class _RunBudget:
    """Per-run counters Kairo keeps itself; the executor's counters are not trusted.

    ``authorized_actions`` and ``reserved_cost_units`` always include approvals
    that have not reported back yet, so the budget cap can never be overrun by
    many approvals in flight. Under the ``at_execution`` charging level an
    approval that provably never ran (its receipt expired with no result, or
    the executor reported it unexecuted) is refunded; under
    ``at_authorization`` nothing is ever refunded.
    """

    started_monotonic: float
    authorized_actions: int = 0
    reserved_cost_units: int = 0
    seen_request_ids: set[str] = field(default_factory=set)
    allowed_requests: dict[str, str] = field(default_factory=dict)
    # request id -> (step cost, receipt expiry wall-clock time), until a result arrives
    pending: dict[str, tuple[int, float]] = field(default_factory=dict)
    # request id -> refunded cost, kept so a late result can be charged again
    refunded: dict[str, int] = field(default_factory=dict)
    refunded_actions: int = 0
    refunded_cost_units: int = 0


# ---------------------------------------------------------------------------
# Section: the decision provider
# ---------------------------------------------------------------------------

class KairoDecisionProvider:
    """Kairo-owned implementation of ``KairoSkillDecisionAuthority``."""

    def __init__(self, *, custody: KairoKeyCustody, run_store: KairoRunStore | None = None,
                 profile: SecurityProfile | None = None,
                 receipt_ttl_seconds: float | None = None,
                 allow_unbound_effects: bool | None = None,
                 monotonic: Callable[[], float] = time.monotonic,
                 wall_clock: Callable[[], float] = time.time) -> None:
        # ``custody`` is any signing backend with is_loaded, key_protection,
        # sign_decision(...), and receipt_verifier(...): the DPAPI/plain-file
        # KairoKeyCustody, the CNG ECDSA custody, or a key ring over either.
        if not custody.is_loaded:
            raise ValueError("key custody must be open before Kairo can decide")

        # -- which security level applies --------------------------------
        # The two legacy keyword arguments still work: without a profile they
        # become overrides on ``standard``. Passing both a profile and a legacy
        # argument is refused so there is only ever one source of truth.
        if profile is not None and (receipt_ttl_seconds is not None or allow_unbound_effects is not None):
            raise ValueError("pass either a security profile or the legacy TTL/effects "
                             "arguments, not both")
        if profile is None:
            legacy: dict[str, Any] = {}
            if receipt_ttl_seconds is not None:
                if (type(receipt_ttl_seconds) not in {int, float}
                        or not math.isfinite(receipt_ttl_seconds)
                        or not 0 < receipt_ttl_seconds <= MAX_RECEIPT_TTL_SECONDS):
                    raise ValueError(
                        f"receipt TTL must be within (0, {MAX_RECEIPT_TTL_SECONDS}] seconds")
                legacy["receipt_ttl_seconds"] = float(receipt_ttl_seconds)
            if allow_unbound_effects is not None:
                legacy["unbound_effects"] = "allow" if allow_unbound_effects else "deny"
            # Legacy callers only ever had a DPAPI-or-equivalent custody; take
            # the key protection from the custody actually supplied.
            legacy["key_protection"] = getattr(custody, "key_protection", "dpapi_user")
            profile = build_profile("standard", legacy)
        # The profile must describe the key store actually in use, so a
        # "strict" record can never be produced with a weaker key behind it.
        actual_protection = getattr(custody, "key_protection", None)
        if actual_protection != profile.key_protection:
            raise ValueError(
                f"security profile requires key_protection={profile.key_protection!r} but the "
                f"supplied custody provides {actual_protection!r}; build both with "
                "kairo_authority.factory.build_authority")
        self.profile = profile
        self.custody = custody
        self.run_store = run_store if run_store is not None else KairoRunStore()
        self.receipt_ttl_seconds = profile.receipt_ttl_seconds
        self.allow_unbound_effects = profile.unbound_effects == "allow"
        self.ambiguity_policy = profile.ambiguity
        self.budget_charge = profile.budget_charge
        self._monotonic = monotonic
        self._wall_clock = wall_clock
        self._mcp: dict[str, RegisteredMcpPolicy] = {}
        self._budgets: dict[str, _RunBudget] = {}
        # Records that could not go into a run ledger (unknown or tampered run).
        self._unlogged_records: list[KairoDecisionRecord] = []
        self._lock = threading.RLock()
        self._verifier = custody.receipt_verifier(run_is_open=self.run_store.is_open)

    def __repr__(self) -> str:
        return (f"{type(self).__name__}(policy={POLICY_VERSION!r}, "
                f"security={self.profile.name!r}, servers={sorted(self._mcp)!r})")

    # -- wiring: what the gateway and executor need from Kairo --------------

    def register_mcp_gateway(self, gateway: McpToolBroker) -> RegisteredMcpPolicy:
        """Snapshot the server identity and local policy Kairo will sign against.

        The policy hash comes from the gateway's own ``_policy_fingerprint``
        (the same private call the existing CF-1 fixture uses), because the
        gateway compares receipts against exactly that value. If the gateway's
        policy later changes, its receipts stop matching and calls are refused.
        """
        policy = RegisteredMcpPolicy(
            server_id=gateway.server.server_id,
            server_identity_sha256=gateway.server.fingerprint(),
            policy_sha256=gateway._policy_fingerprint(),  # noqa: SLF001 - see docstring
            allowed_tools=frozenset(gateway.allowed_tools))
        return self.register_mcp_policy(policy)

    def register_mcp_policy(self, policy: RegisteredMcpPolicy) -> RegisteredMcpPolicy:
        """Register a server policy given as plain data (used by the separate
        authority process, which never holds the caller's gateway object)."""
        if not isinstance(policy, RegisteredMcpPolicy):
            raise TypeError("a RegisteredMcpPolicy is required")
        if _ID_RE.fullmatch(policy.server_id) is None or any(
                _ID_RE.fullmatch(tool) is None for tool in policy.allowed_tools):
            raise ValueError("server id and tool names must be stable identifiers")
        with self._lock:
            self._mcp[policy.server_id] = policy
        return policy

    def receipt_verifier(self) -> Any:
        """The verifier to give ``McpToolBroker(decision_receipt_verifier=...)``."""
        return self._verifier

    # -- protocol: run lifecycle --------------------------------------------

    def begin_skill_run(self, *, run_id: str, task_goal: KairoTaskGoal,
                        goal_skill_binding: KairoGoalSkillBinding,
                        contract: SkillContract,
                        parameters: Mapping[str, Any]) -> tuple[str, str]:
        """Pin the run in Kairo's store and return (goal hash, observation hash)."""
        if type(task_goal) is not KairoTaskGoal or not isinstance(contract, SkillContract) \
                or type(goal_skill_binding) is not KairoGoalSkillBinding:
            raise KairoRunRefused("Kairo runs require typed goal, contract, and binding")
        # Kairo re-validates the binding itself; it does not rely on the
        # executor having done so.
        try:
            goal_skill_binding.validate_for(goal=task_goal, contract=contract)
        except ValueError as exc:
            raise KairoRunRefused(f"goal-skill binding is invalid: {exc}") from exc
        with self._lock:
            # Scheduled key rotation (when the user's level sets one) happens
            # between runs, never in the middle of a decision.
            rotate_if_due = getattr(self.custody, "rotate_if_due", None)
            if callable(rotate_if_due):
                rotate_if_due()
            try:
                hashes = self.run_store.open_run(
                    run_id=run_id, task_goal=task_goal, contract=contract,
                    goal_skill_binding=goal_skill_binding, parameters=dict(parameters))
            except RunStateError as exc:
                raise KairoRunRefused(str(exc)) from exc
            self._budgets[run_id] = _RunBudget(started_monotonic=self._monotonic())
            return hashes

    def active_goal_sha256(self, run_id: str) -> str:
        return self.run_store.active_goal_sha256(run_id)

    def active_observation_sha256(self, run_id: str) -> str:
        return self.run_store.active_observation_sha256(run_id)

    def finish_skill_run(self, *, run_id: str, status: str) -> None:
        with self._lock:
            self.run_store.close_run(run_id, status=status)
            budget = self._budgets.get(run_id)
            if budget is not None:
                budget.allowed_requests.clear()

    # -- protocol: the decision itself --------------------------------------

    def authorize_tool_step(self, *, request_id: str, run_id: str,
                            contract: SkillContract, step: ToolCallStep,
                            arguments: Mapping[str, Any],
                            prior_outputs: Mapping[str, Mapping[str, Any]],
                            goal_sha256: str, goal_skill_binding_sha256: str,
                            observation_sha256: str) -> KairoDecisionReceipt:
        """Return a signed receipt, or raise KairoDecisionDenied / KairoDecisionAbstained."""
        with self._lock:
            decision_id = f"kd-{uuid4().hex}"
            step_id = step.step_id if isinstance(step, ToolCallStep) else "unknown_step"
            budget = self._budgets.get(run_id) if isinstance(run_id, str) else None
            try:
                snapshot = self._verified_snapshot(run_id)
                if budget is None:
                    raise _deny("unknown_run", "Kairo has no budget record for this run")
                self._check_request_id(request_id, budget)
                # Under at_execution charging, approvals whose receipts expired
                # without any result are refunded before the budget check.
                self._refund_expired(run_id, budget)
                basis, signing = self._evaluate(
                    snapshot=snapshot, budget=budget, request_id=request_id,
                    contract=contract, step=step, arguments=arguments,
                    prior_outputs=prior_outputs, goal_sha256=goal_sha256,
                    binding_sha256=goal_skill_binding_sha256,
                    observation_sha256=observation_sha256)
            except _Verdict as verdict:
                if budget is not None and isinstance(request_id, str):
                    budget.seen_request_ids.add(request_id)
                self._refuse(decision_id, run_id, request_id, step_id, verdict,
                             source="kairo_executor", basis={"verdict": verdict.reason_code})

            # All rules passed. Record the decision basis BEFORE signing.
            basis_sha256 = _sha256_json(basis)
            self.run_store.append_decision(run_id, {
                "decision_id": decision_id, "request_id": request_id, "step_id": step_id,
                "outcome": "allow", "reason_code": "all_checks_passed",
                "basis": basis, "basis_sha256": basis_sha256,
                "policy_version": POLICY_VERSION, "source": "kairo_executor"})
            now = self._wall_clock()
            receipt = self.custody.sign_decision(
                decision_id=decision_id, request_id=request_id, run_id=run_id,
                goal_sha256=goal_sha256,
                goal_skill_binding_sha256=goal_skill_binding_sha256,
                contract_sha256=signing["contract_sha256"],
                skill_id=contract.skill_id, skill_version=contract.version,
                step_id=step.step_id, server_id=step.server_id,
                server_identity_sha256=signing["server_identity_sha256"],
                tool_name=step.tool_name,
                tool_schema_sha256=signing["tool_schema_sha256"],
                arguments_sha256=signing["arguments_sha256"],
                policy_sha256=signing["policy_sha256"],
                observation_sha256=observation_sha256,
                decision_basis_sha256=basis_sha256,
                issued_at=now,
                expires_at=now + min(self.receipt_ttl_seconds, signing["remaining_seconds"]))
            # Kairo checks its own signature with the same verifier the gateway uses.
            if not self._verifier.verify(receipt):
                raise RuntimeError("Kairo could not verify its own decision receipt")
            self.run_store.append_decision(run_id, {
                "decision_id": decision_id, "request_id": request_id, "step_id": step_id,
                "outcome": "allow", "event": "receipt_issued",
                "receipt_sha256": receipt.fingerprint(), "key_id": receipt.key_id,
                "expires_at": receipt.expires_at})
            # Reserve budget now under BOTH charging levels, so approvals still
            # in flight can never overrun the cap. Whether an approval that
            # never ran is later refunded depends on the user's level.
            budget.seen_request_ids.add(request_id)
            budget.allowed_requests[request_id] = step.step_id
            budget.authorized_actions += 1
            budget.reserved_cost_units += step.cost_units
            budget.pending[request_id] = (step.cost_units, receipt.expires_at)
            return receipt

    # -- budget refunds (only under the at_execution charging level) ---------

    def report_not_executed(self, *, run_id: str, request_id: str, reason: str) -> bool:
        """The executor says an approved step never ran. Refund it if the level allows.

        Returns True when budget was refunded. Under ``at_authorization`` the
        report is still written to the ledger but nothing is refunded.
        """
        with self._lock:
            budget = self._budgets.get(run_id)
            if budget is None or request_id not in budget.pending:
                return False
            refunded = self.budget_charge == "at_execution"
            if refunded:
                self._refund(budget, request_id)
            self.run_store.append_decision(run_id, {
                "event": "approval_not_executed", "request_id": request_id,
                "reason": str(reason)[:256], "refunded": refunded,
                "budget_charge": self.budget_charge}, allow_closed=True)
            return refunded

    def _refund_expired(self, run_id: str, budget: _RunBudget) -> None:
        if self.budget_charge != "at_execution":
            return
        now = self._wall_clock()
        for request_id, (_, expires_at) in list(budget.pending.items()):
            # The gateway refuses a receipt at or after its expiry, so an
            # approval with no result by then can no longer start.
            if now >= expires_at:
                self._refund(budget, request_id)
                self.run_store.append_decision(run_id, {
                    "event": "approval_expired_unexecuted", "request_id": request_id,
                    "refunded": True, "budget_charge": self.budget_charge})

    @staticmethod
    def _refund(budget: _RunBudget, request_id: str) -> None:
        cost, _ = budget.pending.pop(request_id)
        budget.authorized_actions -= 1
        budget.reserved_cost_units -= cost
        budget.refunded_actions += 1
        budget.refunded_cost_units += cost
        # Remember the refund: a call that started just before its receipt
        # expired may still report a result. That late result is accepted and
        # charged again rather than dropped, so the log never loses an action
        # that really happened. The request id stays "seen" (no replays).
        budget.refunded[request_id] = cost

    @staticmethod
    def _charge_on_result(budget: _RunBudget, request_id: str) -> None:
        # A result arrived: the approval is no longer pending. If it had been
        # refunded as expired, charge it again because it evidently ran.
        if request_id in budget.pending:
            budget.pending.pop(request_id)
        elif request_id in budget.refunded:
            cost = budget.refunded.pop(request_id)
            budget.authorized_actions += 1
            budget.reserved_cost_units += cost
            budget.refunded_actions -= 1
            budget.refunded_cost_units -= cost

    def accept_verified_observation(self, *, run_id: str, contract: SkillContract,
                                    step: ToolCallStep,
                                    observation: VerifiedStepObservation) -> None:
        """Append a verified result to the run log, only for a step Kairo allowed."""
        with self._lock:
            snapshot = self._verified_snapshot_or_raise(run_id)
            budget = self._budgets.get(run_id)
            if budget is None:
                raise PermissionError("observation for a run Kairo did not start")
            if not isinstance(contract, SkillContract) or contract.fingerprint() != snapshot.contract_sha256:
                raise PermissionError("observation names a different skill contract")
            if not isinstance(observation, VerifiedStepObservation) or not isinstance(step, ToolCallStep):
                raise PermissionError("observation must be a typed verified step observation")
            if observation.expected_fingerprint() != observation.observation_sha256:
                raise PermissionError("observation fingerprint does not match its content")
            if observation.step_id != step.step_id:
                raise PermissionError("observation belongs to another step")
            if budget.allowed_requests.get(observation.request_id) != step.step_id:
                raise PermissionError("observation does not answer a request Kairo allowed")
            if observation.request_id in snapshot.observed_request_ids:
                raise PermissionError("an observation for this request was already accepted")
            self._charge_on_result(budget, observation.request_id)
            self.run_store.append_observation(run_id, {
                "request_id": observation.request_id,
                "step_id": observation.step_id,
                "verifier_id": observation.verifier_id,
                "raw_result_sha256": observation.raw_result_sha256,
                "observation_sha256": observation.observation_sha256,
                "values": observation.values,
                "evidence_refs": list(observation.evidence_refs),
            })

    # -- advisory proposals: evaluated, never signed, never budgeted ---------

    def evaluate_proposal(self, proposal: AdvisoryStepProposal) -> KairoDecisionRecord:
        """Judge a model's step suggestion with the same rules; return an unsigned record."""
        if not isinstance(proposal, AdvisoryStepProposal):
            raise TypeError("only typed AdvisoryStepProposal values are accepted")
        with self._lock:
            decision_id = f"kp-{uuid4().hex}"
            request_id = f"proposal-{uuid4().hex[:24]}"
            budget = self._budgets.get(proposal.run_id)
            outcome: DecisionOutcome = "allow"
            reason, detail = "eligible_if_requested_by_executor", "advisory proposal passed policy"
            basis: dict[str, Any] = {}
            try:
                snapshot = self._verified_snapshot(proposal.run_id)
                if budget is None:
                    raise _deny("unknown_run", "Kairo has no budget record for this run")
                step = self._find_tool_step(snapshot.contract, proposal.step_id)
                basis, _ = self._evaluate(
                    snapshot=snapshot, budget=budget, request_id=request_id,
                    contract=snapshot.contract, step=step, arguments=proposal.arguments,
                    prior_outputs=snapshot.verified_outputs,
                    goal_sha256=snapshot.goal_sha256,
                    binding_sha256=snapshot.binding_sha256,
                    observation_sha256=snapshot.observation_sha256)
            except _Verdict as verdict:
                outcome, reason, detail = verdict.outcome, verdict.reason_code, verdict.detail
            basis = {**basis, "proposer_id": proposal.proposer_id,
                     "rationale_sha256": hashlib.sha256(
                         proposal.rationale.encode("utf-8")).hexdigest(),
                     "proposal_arguments_sha256": _sha256_json(proposal.arguments)}
            record = KairoDecisionRecord(
                decision_id=decision_id, run_id=proposal.run_id, request_id=request_id,
                step_id=proposal.step_id, outcome=outcome, reason_code=reason,
                detail=detail, basis_sha256=_sha256_json(basis),
                source="advisory_proposal", signed=False, receipt_sha256=None,
                decided_at=self._wall_clock())
            self._log_record(record)
            return record

    def decision_records(self, run_id: str) -> tuple[dict[str, Any], ...]:
        """Return the run's decision ledger entries (verified first)."""
        return self.run_store.decisions(run_id)

    def unlogged_records(self) -> tuple[KairoDecisionRecord, ...]:
        """Refusals for unknown or tampered runs, which have no trustworthy ledger."""
        return tuple(self._unlogged_records)

    # -- the ordered decision rules -----------------------------------------

    def _evaluate(self, *, snapshot: RunSnapshot, budget: _RunBudget, request_id: str,
                  contract: SkillContract, step: ToolCallStep, arguments: Mapping[str, Any],
                  prior_outputs: Mapping[str, Mapping[str, Any]], goal_sha256: str,
                  binding_sha256: str, observation_sha256: str
                  ) -> tuple[dict[str, Any], dict[str, Any]]:
        checks: list[str] = []

        # Rule 3: every caller-supplied fingerprint must equal Kairo's own state.
        if not snapshot.open:
            raise _deny("run_closed", "run is already finished")
        if goal_sha256 != snapshot.goal_sha256:
            raise _deny("stale_goal_fingerprint", "goal hash is not the run's active goal")
        if goal_sha256 != snapshot.pinned_goal_sha256:
            raise _deny("goal_revised_since_run_start",
                        "the active goal differs from the goal pinned at run start")
        if not isinstance(contract, SkillContract):
            raise _deny("contract_untyped", "a validated SkillContract is required")
        contract_sha256 = contract.fingerprint()
        if contract_sha256 != snapshot.contract_sha256:
            raise _deny("stale_contract_fingerprint", "contract differs from the pinned contract")
        if binding_sha256 != snapshot.binding_sha256:
            raise _deny("stale_binding_fingerprint", "binding hash differs from the pinned binding")
        if observation_sha256 != snapshot.observation_sha256:
            raise _deny("stale_observation_fingerprint",
                        "observation hash is not the head of Kairo's run log")
        checks.append("fingerprints_current")

        # Rule 4: re-run the binder's own validation on the active goal.
        try:
            snapshot.binding.validate_for(goal=snapshot.goal, contract=contract)
        except ValueError as exc:
            raise _deny("goal_skill_binding_invalid", str(exc)) from exc
        checks.append("goal_skill_binding_valid")

        # Rule 5: unresolved ambiguity. At most levels Kairo must ask, not act.
        # Under the user's "proceed_and_record" choice it decides anyway and
        # writes the open flags into the signed basis, so the record shows it.
        unresolved = sorted(flag.flag_id for flag in snapshot.goal.ambiguity_flags
                            if flag.status == "unresolved")
        if unresolved and self.ambiguity_policy == "abstain":
            raise _abstain("unresolved_ambiguity",
                           f"goal has unresolved ambiguity flags: {unresolved}")
        checks.append("ambiguity_waived_by_profile" if unresolved else "no_unresolved_ambiguity")

        # Rule 6: forbidden changes, preservation constraints, unrequested effects.
        self._check_effects(snapshot.goal, snapshot.binding, contract)
        checks.append("effects_permitted")

        # Rule 7: the exact step, server, tool, and identity Kairo registered.
        if not isinstance(step, ToolCallStep):
            raise _deny("step_untyped", "only tool-call steps are decided")
        if self._find_tool_step(contract, step.step_id) != step:
            raise _deny("step_not_in_contract", "step differs from the contract's step")
        registered = self._mcp.get(step.server_id)
        if registered is None:
            raise _deny("server_not_registered", "Kairo has not registered this MCP server")
        if step.tool_name not in registered.allowed_tools:
            raise _deny("tool_not_allowlisted", "tool is not on Kairo's registered allowlist")
        tool_bindings = [binding for binding in contract.tool_bindings
                         if binding.server_id == step.server_id
                         and binding.tool_name == step.tool_name]
        if len(tool_bindings) != 1:
            raise _deny("tool_binding_missing", "contract has no exact binding for this tool")
        if tool_bindings[0].server_identity_sha256 != registered.server_identity_sha256:
            raise _deny("server_identity_mismatch",
                        "contract binds a different MCP server identity than Kairo registered")
        checks.append("step_server_tool_registered")

        # Rule 8: arguments and prior outputs must match Kairo's own log.
        if _canonical(_json_copy(prior_outputs)) != _canonical(snapshot.verified_outputs):
            raise _deny("prior_outputs_mismatch",
                        "supplied prior outputs differ from Kairo's verified observation log")
        expected_arguments = self._expected_arguments(step, snapshot)
        supplied_arguments = _json_copy(arguments)
        if _canonical(supplied_arguments) != _canonical(expected_arguments):
            raise _deny("argument_mismatch",
                        "arguments differ from what Kairo resolves from its own state")
        checks.append("arguments_match_kairo_state")

        # Rule 9: contract preconditions on Kairo-pinned inputs.
        for claim in contract.preconditions:
            if claim.state == "refuted":
                raise _deny("precondition_refuted_by_evidence",
                            f"precondition {claim.claim_id} is refuted by recorded evidence")
            try:
                holds = _evaluate_predicate(claim.predicate, snapshot.parameters,
                                            snapshot.verified_outputs)
            except _Unobservable as exc:
                raise _abstain("precondition_unobservable",
                               f"precondition {claim.claim_id}: {exc}") from exc
            if not holds:
                raise _deny("precondition_unsatisfied",
                            f"precondition {claim.claim_id} is false on Kairo's inputs")
        checks.append("preconditions_hold")

        # Rule 10: budgets - the stricter of the goal's caps and the contract's.
        limits = snapshot.goal.resource_limits
        max_actions = min(limits.max_actions, contract.cost_budget.max_tool_calls)
        max_cost = min(limits.max_cost_units, contract.cost_budget.max_cost_units)
        max_seconds = min(float(limits.max_duration_seconds),
                          float(contract.cost_budget.max_duration_seconds))
        elapsed = self._monotonic() - budget.started_monotonic
        if budget.authorized_actions + 1 > max_actions:
            raise _deny("budget_actions_exhausted",
                        f"{budget.authorized_actions} of {max_actions} actions already authorized")
        if budget.reserved_cost_units + step.cost_units > max_cost:
            raise _deny("budget_cost_exhausted",
                        f"{budget.reserved_cost_units}+{step.cost_units} exceeds {max_cost} cost units")
        if elapsed >= max_seconds:
            raise _deny("budget_time_exhausted",
                        f"{elapsed:.3f}s elapsed of {max_seconds:.3f}s allowed")
        checks.append("budgets_available")

        arguments_sha256 = hashlib.sha256(_canonical(supplied_arguments).encode("utf-8")).hexdigest()
        basis = {
            "policy_version": POLICY_VERSION, "run_id": snapshot.run_id,
            "request_id": request_id, "step_id": step.step_id,
            "goal_sha256": goal_sha256, "contract_sha256": contract_sha256,
            "goal_skill_binding_sha256": binding_sha256,
            "observation_sha256": observation_sha256,
            "arguments_sha256": arguments_sha256,
            "prior_outputs_sha256": _sha256_json(snapshot.verified_outputs),
            "server_identity_sha256": registered.server_identity_sha256,
            "tool_schema_sha256": tool_bindings[0].tool_schema_sha256,
            "mcp_policy_sha256": registered.policy_sha256,
            "budget": {"actions_before": budget.authorized_actions, "max_actions": max_actions,
                       "cost_before": budget.reserved_cost_units, "step_cost": step.cost_units,
                       "max_cost": max_cost, "elapsed_seconds": round(elapsed, 6),
                       "max_seconds": max_seconds, "charge": self.budget_charge,
                       "refunded_actions": budget.refunded_actions},
            "checks": checks,
            # Which user-chosen security level this decision was made under.
            "security": self.profile.audit_summary(),
        }
        if unresolved:
            basis["waived_ambiguity_flags"] = unresolved
        signing = {
            "contract_sha256": contract_sha256,
            "server_identity_sha256": registered.server_identity_sha256,
            "tool_schema_sha256": tool_bindings[0].tool_schema_sha256,
            "arguments_sha256": arguments_sha256,
            "policy_sha256": registered.policy_sha256,
            "remaining_seconds": max(0.001, max_seconds - elapsed),
        }
        return basis, signing

    def _check_effects(self, goal: KairoTaskGoal, binding: KairoGoalSkillBinding,
                       contract: SkillContract) -> None:
        effects = {claim.claim_id: claim for claim in contract.effects}
        non_effects = {claim.claim_id: claim for claim in contract.non_effects}
        # Evidence-based: a bound claim whose recorded state is "refuted".
        for entry in binding.bindings:
            if entry.role == "desired_outcome":
                claim = effects.get(entry.skill_claim_id)
                if claim is not None and claim.state == "refuted":
                    raise _deny("desired_effect_refuted",
                                f"evidence refutes effect {claim.claim_id}")
            else:
                claim = non_effects.get(entry.skill_claim_id)
                if claim is not None and claim.state == "refuted":
                    code = ("forbidden_change_evidenced" if entry.role == "forbidden_change"
                            else "preservation_violation_evidenced")
                    raise _deny(code, f"evidence refutes non-effect {claim.claim_id}")
        # Declaration-based: the contract literally lists a forbidden change as
        # an effect or an allowed side effect (text match only, not meaning).
        forbidden_texts: set[str] = set()
        for requirement in goal.forbidden_changes:
            text = _normalized_text(requirement.statement)
            forbidden_texts.add(text)
            for prefix in _NEGATION_PREFIXES:
                if text.startswith(prefix) and len(text) > len(prefix):
                    forbidden_texts.add(text[len(prefix):])
        declared = [claim.statement for claim in contract.effects] + list(contract.allowed_side_effects)
        for statement in declared:
            if _normalized_text(statement) in forbidden_texts:
                raise _deny("forbidden_effect_declared",
                            "the contract declares an effect the goal forbids")
        # Scope: every effect must serve a requested outcome unless allowed.
        if not self.allow_unbound_effects:
            bound = {entry.skill_claim_id for entry in binding.bindings
                     if entry.role == "desired_outcome"}
            unbound = sorted(set(effects) - bound)
            if unbound:
                raise _deny("unrequested_effect",
                            f"contract effects not bound to any desired outcome: {unbound}")

    def _expected_arguments(self, step: ToolCallStep, snapshot: RunSnapshot) -> dict[str, Any]:
        expected: dict[str, Any] = {}
        for binding in step.arguments:
            if binding.literal_json is not None:
                expected[binding.name] = json.loads(binding.literal_json)
                continue
            value = _resolve_ref(binding.source, snapshot.parameters, snapshot.verified_outputs)
            if value is _MISSING:
                raise _abstain("argument_source_unobserved",
                               f"argument {binding.name} has no verified source value yet")
            expected[binding.name] = value
        return _json_copy(expected)

    # -- small helpers ------------------------------------------------------

    @staticmethod
    def _find_tool_step(contract: SkillContract, step_id: str) -> ToolCallStep:
        matches: list[ToolCallStep] = []

        def visit(items: tuple[Any, ...]) -> None:
            for item in items:
                if isinstance(item, ToolCallStep) and item.step_id == step_id:
                    matches.append(item)
                elif isinstance(item, BranchStep):
                    visit(item.when_true)
                    visit(item.when_false)
                elif isinstance(item, RepeatStep):
                    visit(item.body)

        visit(contract.steps)
        if len(matches) != 1:
            raise _deny("step_not_in_contract", "step id names no single tool-call step")
        return matches[0]

    @staticmethod
    def _check_request_id(request_id: object, budget: _RunBudget) -> None:
        if not isinstance(request_id, str) or _ID_RE.fullmatch(request_id) is None:
            raise _deny("request_id_invalid", "request id must be a stable identifier")
        if request_id in budget.seen_request_ids:
            raise _deny("replayed_request", "this request id was already decided in this run")

    def _verified_snapshot(self, run_id: str) -> RunSnapshot:
        try:
            return self.run_store.snapshot(run_id)
        except RunLogTamperedError as exc:
            raise _abstain("run_log_integrity_failed", str(exc)) from exc
        except RunStateError as exc:
            raise _deny("unknown_or_closed_run", str(exc)) from exc

    def _verified_snapshot_or_raise(self, run_id: str) -> RunSnapshot:
        return self.run_store.snapshot(run_id)

    def _refuse(self, decision_id: str, run_id: str, request_id: object, step_id: str,
                verdict: _Verdict, *, source: Literal["kairo_executor", "advisory_proposal"],
                basis: Mapping[str, Any]) -> None:
        record = KairoDecisionRecord(
            decision_id=decision_id, run_id=str(run_id)[:128],
            request_id=str(request_id)[:128], step_id=step_id,
            outcome=verdict.outcome, reason_code=verdict.reason_code,
            detail=verdict.detail[:1024], basis_sha256=_sha256_json(dict(basis)),
            source=source, signed=False, receipt_sha256=None,
            decided_at=self._wall_clock())
        self._log_record(record)
        if verdict.outcome == "abstain":
            raise KairoDecisionAbstained(record)
        raise KairoDecisionDenied(record)

    def _log_record(self, record: KairoDecisionRecord) -> None:
        # Prefer the run's own hash-chained ledger; fall back to memory when
        # the run is unknown, closed, or its ledger can no longer be trusted.
        try:
            self.run_store.append_decision(record.run_id, record.to_dict(), allow_closed=True)
        except (RunStateError, RunLogTamperedError):
            self._unlogged_records.append(record)


# ---------------------------------------------------------------------------
# Section: predicate and value-reference evaluation on Kairo-owned data
#
# Mirrors SkillExecutor's predicate semantics, but reads ONLY Kairo's pinned
# parameters and verified observation log, never caller-supplied values.
# ---------------------------------------------------------------------------

class _Unobservable(Exception):
    """A predicate input is missing or has a type the operator cannot compare."""


def _json_copy(value: Any) -> Any:
    try:
        return json.loads(_canonical(dict(value) if isinstance(value, Mapping) else value))
    except (TypeError, ValueError) as exc:
        raise _deny("non_json_input", "decision input is not plain finite JSON") from exc


def _resolve_ref(reference: ValueRef | None, parameters: Mapping[str, Any],
                 outputs: Mapping[str, Mapping[str, Any]]) -> Any:
    if reference is None:
        return _MISSING
    if reference.kind == "parameter":
        base: Any = parameters.get(reference.name, _MISSING)
    else:
        base = outputs.get(reference.step_id, _MISSING)
    for part in reference.path:
        if base is _MISSING:
            return _MISSING
        if isinstance(base, dict) and isinstance(part, str):
            base = base.get(part, _MISSING)
        elif isinstance(base, list) and type(part) is int and 0 <= part < len(base):
            base = base[part]
        else:
            return _MISSING
    return base


def _json_equal(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if type(left) in {int, float} and type(right) in {int, float}:
        return left == right
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_json_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_json_equal(left[k], right[k]) for k in left)
    return type(left) is type(right) and left == right


def _evaluate_predicate(predicate: Predicate, parameters: Mapping[str, Any],
                        outputs: Mapping[str, Mapping[str, Any]]) -> bool:
    value = _resolve_ref(predicate.value, parameters, outputs)
    if predicate.operator == "exists":
        return value is not _MISSING
    if value is _MISSING:
        raise _Unobservable("predicate input has no value")
    if predicate.operator == "truthy":
        return bool(value)
    operand = json.loads(predicate.operand_json)
    if predicate.operator == "eq":
        return _json_equal(value, operand)
    if predicate.operator == "ne":
        return not _json_equal(value, operand)
    if predicate.operator == "contains":
        if isinstance(value, str) and isinstance(operand, str):
            return operand in value
        if isinstance(value, list):
            return any(_json_equal(item, operand) for item in value)
        if isinstance(value, dict) and isinstance(operand, str):
            return operand in value
        raise _Unobservable("contains operands have incompatible types")
    numbers = (type(value) in {int, float} and type(operand) in {int, float})
    strings = isinstance(value, str) and isinstance(operand, str)
    if not (numbers or strings):
        raise _Unobservable("ordered comparison operands have incompatible types")
    if predicate.operator == "lt":
        return value < operand
    if predicate.operator == "lte":
        return value <= operand
    if predicate.operator == "gt":
        return value > operand
    if predicate.operator == "gte":
        return value >= operand
    raise _Unobservable("unsupported predicate operator")
