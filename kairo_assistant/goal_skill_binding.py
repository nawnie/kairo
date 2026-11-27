"""Source-only, fail-closed bindings from typed task claims to skill claims.

This records an explicit relation between a task goal and an existing skill
contract. SkillExecutor validates the relation before a run and carries its hash
through authorization. The binding grants no execution authority and signs
nothing. Matching is limited to the same claim role and normalized statement
text; it does not prove semantic understanding or truth.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import unicodedata
from typing import Literal, Sequence

from .skill_contract import KnowledgeClaim, SkillContract
from .task_goal import GoalRequirement, KairoTaskGoal


GoalClaimRole = Literal[
    "desired_outcome",
    "preservation_constraint",
    "forbidden_change",
]


@dataclass(frozen=True)
class GoalSkillClaimBinding:
    """Map one typed goal claim to one same-role contract claim by exact text."""

    goal_claim_id: str
    role: GoalClaimRole
    skill_claim_id: str

    def __post_init__(self) -> None:
        for label, value in (("goal claim id", self.goal_claim_id),
                             ("skill claim id", self.skill_claim_id)):
            if (not isinstance(value, str) or not value.strip()
                    or value != value.strip() or len(value) > 128):
                raise ValueError(f"{label} must be a non-empty bounded identifier")
        if not isinstance(self.role, str) or self.role not in {
                "desired_outcome", "preservation_constraint", "forbidden_change"}:
            raise ValueError("unsupported goal claim role")


@dataclass(frozen=True)
class KairoGoalSkillBinding:
    """A bounded relationship record, not a decision or execution permit."""

    goal_sha256: str
    contract_sha256: str
    bindings: tuple[GoalSkillClaimBinding, ...]
    schema_version: Literal["kairo.goal_skill_binding.v1"] = (
        "kairo.goal_skill_binding.v1"
    )
    execution_authority: Literal["none"] = "none"

    def __post_init__(self) -> None:
        if self.schema_version != "kairo.goal_skill_binding.v1":
            raise ValueError("unsupported goal-skill binding schema")
        if self.execution_authority != "none":
            raise ValueError("goal-skill bindings cannot grant execution authority")
        for label, digest in (("goal fingerprint", self.goal_sha256),
                              ("contract fingerprint", self.contract_sha256)):
            if (not isinstance(digest, str) or len(digest) != 64
                    or any(char not in "0123456789abcdef" for char in digest)):
                raise ValueError(f"{label} must be a lowercase SHA-256 digest")
        if isinstance(self.bindings, (str, bytes)) or not isinstance(
                self.bindings, Sequence):
            raise ValueError("bindings must be a bounded sequence of typed records")
        if len(self.bindings) > 384:
            raise ValueError("goal-skill binding count cannot exceed 384")
        entries = tuple(self.bindings)
        if not entries or len(entries) > 384:
            raise ValueError("goal-skill binding count must be between 1 and 384")
        if any(not isinstance(entry, GoalSkillClaimBinding) for entry in entries):
            raise ValueError("bindings must contain typed goal-skill claim records")
        if len({entry.goal_claim_id for entry in entries}) != len(entries):
            raise ValueError("each goal claim can be bound only once")
        if len({entry.skill_claim_id for entry in entries}) != len(entries):
            raise ValueError("each skill claim can be bound only once")
        object.__setattr__(self, "bindings", tuple(sorted(
            entries, key=lambda entry: (entry.role, entry.goal_claim_id,
                                        entry.skill_claim_id))))

    @classmethod
    def bind(cls, *, goal: KairoTaskGoal, contract: SkillContract,
             bindings: Sequence[GoalSkillClaimBinding]) -> KairoGoalSkillBinding:
        """Build only a complete, unique, same-role, exact-text binding set."""
        if not isinstance(goal, KairoTaskGoal):
            raise ValueError("binding requires a typed KairoTaskGoal")
        if not isinstance(contract, SkillContract):
            raise ValueError("binding requires a validated SkillContract")
        if isinstance(bindings, (str, bytes)) or not isinstance(bindings, Sequence):
            raise ValueError("bindings must be a bounded sequence of typed records")
        if len(bindings) > 384:
            raise ValueError("goal-skill binding count cannot exceed 384")
        entries = tuple(bindings)
        if any(not isinstance(entry, GoalSkillClaimBinding) for entry in entries):
            raise ValueError("bindings must contain typed goal-skill claim records")
        cls._validate_claim_mapping(goal, contract, entries)
        return cls(goal.fingerprint(), contract.fingerprint(), entries)

    def validate_for(self, *, goal: KairoTaskGoal,
                     contract: SkillContract) -> None:
        """Recheck content fingerprints and every mapping before a future use."""
        if not isinstance(goal, KairoTaskGoal):
            raise ValueError("binding validation requires a typed KairoTaskGoal")
        if not isinstance(contract, SkillContract):
            raise ValueError("binding validation requires a validated SkillContract")
        if self.goal_sha256 != goal.fingerprint():
            raise ValueError("binding belongs to a different task goal")
        if self.contract_sha256 != contract.fingerprint():
            raise ValueError("binding belongs to a different skill contract")
        self._validate_claim_mapping(goal, contract, self.bindings)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "execution_authority": self.execution_authority,
            "goal_sha256": self.goal_sha256,
            "contract_sha256": self.contract_sha256,
            "bindings": [asdict(entry) for entry in self.bindings],
        }

    def fingerprint(self) -> str:
        payload = json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"))
        return sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _validate_claim_mapping(
            goal: KairoTaskGoal, contract: SkillContract,
            entries: tuple[GoalSkillClaimBinding, ...]) -> None:
        goal_groups: dict[GoalClaimRole, dict[str, GoalRequirement]] = {
            "desired_outcome": {claim.claim_id: claim
                                for claim in goal.desired_outcomes},
            "preservation_constraint": {claim.claim_id: claim
                                         for claim in goal.preservation_constraints},
            "forbidden_change": {claim.claim_id: claim
                                 for claim in goal.forbidden_changes},
        }
        contract_groups: dict[str, dict[str, KnowledgeClaim]] = {
            "effect": {claim.claim_id: claim for claim in contract.effects},
            "non_effect": {claim.claim_id: claim for claim in contract.non_effects},
        }
        role_by_goal_id = {
            claim_id: role
            for role, claims in goal_groups.items()
            for claim_id in claims
        }
        if len(role_by_goal_id) != sum(len(claims) for claims in goal_groups.values()):
            raise ValueError("task goal contains claim ids that are not unique by role")
        contract_claim_ids = [claim.claim_id for claims in (
            contract.preconditions, contract.effects, contract.non_effects)
            for claim in claims]
        skill_claim_ids = [claim_id for claims in contract_groups.values()
                           for claim_id in claims]
        if len(contract_claim_ids) != len(set(contract_claim_ids)):
            raise ValueError("skill contract claim ids are not unique")
        if len(skill_claim_ids) != len(set(skill_claim_ids)):
            raise ValueError("skill contract claim ids are not unique across effects")

        if len(entries) != len(role_by_goal_id):
            raise ValueError("every task goal claim requires exactly one binding")
        if len({entry.goal_claim_id for entry in entries}) != len(entries):
            raise ValueError("each goal claim can be bound only once")
        if len({entry.skill_claim_id for entry in entries}) != len(entries):
            raise ValueError("each skill claim can be bound only once")

        required_goal_ids = set(role_by_goal_id)
        if {entry.goal_claim_id for entry in entries} != required_goal_ids:
            raise ValueError("bindings must cover all and only the task goal claims")

        for entry in entries:
            expected_role = role_by_goal_id.get(entry.goal_claim_id)
            if expected_role is None:
                raise ValueError("binding refers to an unknown task goal claim")
            if entry.role != expected_role:
                raise ValueError("binding uses a role different from the task goal")
            goal_claim = goal_groups[expected_role][entry.goal_claim_id]
            target_group = ("effect" if expected_role == "desired_outcome"
                            else "non_effect")
            skill_claim = contract_groups[target_group].get(entry.skill_claim_id)
            if skill_claim is None:
                other_group = ("non_effect" if target_group == "effect" else "effect")
                if entry.skill_claim_id in contract_groups[other_group]:
                    raise ValueError("binding maps a goal role to the wrong contract section")
                raise ValueError("binding refers to an unknown contract claim in its role")
            if _normalized_text(goal_claim.statement) != _normalized_text(skill_claim.statement):
                raise ValueError(
                    "goal and skill claim text must match exactly after case/whitespace "
                    "normalization; semantic paraphrase is not inferred"
                )


def _normalized_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split()).casefold()
