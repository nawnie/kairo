"""Typed task goals for Kairo-owned planning context.

These records describe what Kairo is trying to achieve and preserve. They are
not plans, permissions, decision receipts, or evidence that a goal was
interpreted correctly.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import math
import re
from typing import Literal


SCHEMA = "kairo.typed-task-goal.v1"
MAX_GOAL_JSON_BYTES = 262_144
MAX_TEXT_BYTES = 8_192
MAX_RESOURCE_COUNT = 1_000_000
_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _identifier(value: object, label: str) -> None:
    if not isinstance(value, str) or _ID_RE.fullmatch(value) is None:
        raise ValueError(f"{label} must be a stable identifier")


def _text(value: object, label: str) -> None:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"{label} must be non-empty, NUL-free bounded text")
    try:
        encoded_size = len(value.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ValueError(f"{label} must be valid UTF-8 text") from exc
    if encoded_size > MAX_TEXT_BYTES:
        raise ValueError(f"{label} must be non-empty, NUL-free bounded text")


def _string_refs(value: object, label: str) -> tuple[str, ...]:
    if not isinstance(value, (tuple, list)):
        raise ValueError(f"{label} must be a sequence of references")
    refs = tuple(value)
    if not refs or len(refs) > 256:
        raise ValueError(f"{label} must contain unique, non-empty bounded references")
    for ref in refs:
        if not isinstance(ref, str) or not ref.strip() or "\x00" in ref:
            raise ValueError(f"{label} must contain unique, non-empty bounded references")
        try:
            if len(ref.encode("utf-8")) > MAX_TEXT_BYTES:
                raise ValueError(f"{label} contains an oversized reference")
        except UnicodeEncodeError as exc:
            raise ValueError(f"{label} must contain valid UTF-8 references") from exc
    if len(refs) != len(set(refs)):
        raise ValueError(f"{label} must contain unique, non-empty bounded references")
    return refs


def _reject_constant(token: str) -> object:
    raise ValueError(f"non-finite JSON value is not allowed: {token}")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


@dataclass(frozen=True)
class GoalRequirement:
    """One desired, protected, or forbidden claim with source references."""

    claim_id: str
    statement: str
    source_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        _identifier(self.claim_id, "goal claim id")
        _text(self.statement, "goal claim statement")
        object.__setattr__(self, "source_refs", _string_refs(self.source_refs, "goal claim source refs"))

    def to_dict(self) -> dict[str, object]:
        return {"claim_id": self.claim_id, "statement": self.statement,
                "source_refs": list(self.source_refs)}

    @classmethod
    def from_dict(cls, value: object) -> "GoalRequirement":
        if not isinstance(value, dict) or set(value) != {"claim_id", "statement", "source_refs"}:
            raise ValueError("goal requirement has missing or unsupported fields")
        if not isinstance(value["source_refs"], list) or len(value["source_refs"]) > 256:
            raise ValueError("goal requirement source refs must be a bounded list")
        return cls(value["claim_id"], value["statement"], tuple(value["source_refs"]))


@dataclass(frozen=True)
class GoalResourceLimits:
    """Explicit task caps; a cap is not permission to consume that resource."""

    max_actions: int
    max_cost_units: int
    max_duration_seconds: float
    max_ram_mb: int | None = None
    max_vram_mb: int | None = None

    def __post_init__(self) -> None:
        for label, value in (("max_actions", self.max_actions),
                             ("max_cost_units", self.max_cost_units)):
            if type(value) is not int or not 0 <= value <= MAX_RESOURCE_COUNT:
                raise ValueError(f"{label} must be an integer within the task-goal bound")
        if (type(self.max_duration_seconds) not in {int, float}
                or not math.isfinite(self.max_duration_seconds)
                or not 0 < self.max_duration_seconds <= 31_536_000):
            raise ValueError("max_duration_seconds must be finite, positive, and at most one year")
        for label, value in (("max_ram_mb", self.max_ram_mb),
                             ("max_vram_mb", self.max_vram_mb)):
            if value is not None and (type(value) is not int or not 1 <= value <= MAX_RESOURCE_COUNT):
                raise ValueError(f"{label} must be null or a positive bounded integer")

    def to_dict(self) -> dict[str, int | float | None]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: object) -> "GoalResourceLimits":
        fields = {"max_actions", "max_cost_units", "max_duration_seconds",
                  "max_ram_mb", "max_vram_mb"}
        if not isinstance(value, dict) or set(value) != fields:
            raise ValueError("goal resource limits have missing or unsupported fields")
        return cls(**value)


@dataclass(frozen=True)
class AmbiguityFlag:
    """An uncertainty Kairo must carry forward or resolve with evidence."""

    flag_id: str
    question: str
    status: Literal["unresolved", "resolved"] = "unresolved"
    resolution_ref: str | None = None

    def __post_init__(self) -> None:
        _identifier(self.flag_id, "ambiguity flag id")
        _text(self.question, "ambiguity question")
        if not isinstance(self.status, str) or self.status not in {"unresolved", "resolved"}:
            raise ValueError("ambiguity status must be unresolved or resolved")
        if self.resolution_ref is not None:
            _text(self.resolution_ref, "ambiguity resolution reference")
        if (self.status == "unresolved") != (self.resolution_ref is None):
            raise ValueError("resolved ambiguities require a reference; unresolved ones must not have one")

    def to_dict(self) -> dict[str, str | None]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: object) -> "AmbiguityFlag":
        fields = {"flag_id", "question", "status", "resolution_ref"}
        if not isinstance(value, dict) or set(value) != fields:
            raise ValueError("ambiguity flag has missing or unsupported fields")
        return cls(**value)


@dataclass(frozen=True)
class KairoTaskGoal:
    """Kairo's typed goal and constraints, without an embedded solution plan."""

    goal_id: str
    request_summary: str
    desired_outcomes: tuple[GoalRequirement, ...]
    preservation_constraints: tuple[GoalRequirement, ...]
    forbidden_changes: tuple[GoalRequirement, ...]
    resource_limits: GoalResourceLimits
    ambiguity_flags: tuple[AmbiguityFlag, ...]
    user_wording_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        _identifier(self.goal_id, "goal id")
        _text(self.request_summary, "request summary")
        for name in ("desired_outcomes", "preservation_constraints", "forbidden_changes"):
            items = tuple(getattr(self, name))
            if any(not isinstance(item, GoalRequirement) for item in items):
                raise ValueError(f"{name} must contain typed goal requirements")
            if len(items) > 128:
                raise ValueError(f"{name} exceeds the bounded claim count")
            object.__setattr__(self, name, items)
        if not self.desired_outcomes:
            raise ValueError("a task goal requires at least one desired outcome")
        all_claims = (self.desired_outcomes + self.preservation_constraints + self.forbidden_changes)
        claim_ids = tuple(item.claim_id for item in all_claims)
        if len(claim_ids) != len(set(claim_ids)):
            raise ValueError("goal claim ids must be unique across outcome and constraint groups")
        flags = tuple(self.ambiguity_flags)
        if (len(flags) > 128 or any(not isinstance(flag, AmbiguityFlag) for flag in flags)
                or len({flag.flag_id for flag in flags}) != len(flags)):
            raise ValueError("ambiguity flags must be typed, bounded, and uniquely identified")
        object.__setattr__(self, "ambiguity_flags", flags)
        object.__setattr__(self, "user_wording_refs",
                           _string_refs(self.user_wording_refs, "user wording refs"))
        if not isinstance(self.resource_limits, GoalResourceLimits):
            raise ValueError("task goal requires typed resource limits")
        if len(_canonical(self.to_dict())) > MAX_GOAL_JSON_BYTES:
            raise ValueError("typed task goal exceeds the encoded size limit")

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": SCHEMA,
            "goal_id": self.goal_id,
            "request_summary": self.request_summary,
            "desired_outcomes": [item.to_dict() for item in self.desired_outcomes],
            "preservation_constraints": [item.to_dict() for item in self.preservation_constraints],
            "forbidden_changes": [item.to_dict() for item in self.forbidden_changes],
            "resource_limits": self.resource_limits.to_dict(),
            "ambiguity_flags": [item.to_dict() for item in self.ambiguity_flags],
            "user_wording_refs": list(self.user_wording_refs),
        }

    def to_json(self) -> str:
        payload = _canonical(self.to_dict())
        if len(payload) > MAX_GOAL_JSON_BYTES:
            raise ValueError("typed task goal exceeds the encoded size limit")
        return payload.decode("utf-8")

    def fingerprint(self) -> str:
        return sha256(b"kairo.typed-task-goal.v1\0" + _canonical(self.to_dict())).hexdigest()

    @classmethod
    def from_dict(cls, value: object) -> "KairoTaskGoal":
        fields = {
            "schema", "goal_id", "request_summary", "desired_outcomes",
            "preservation_constraints", "forbidden_changes", "resource_limits",
            "ambiguity_flags", "user_wording_refs",
        }
        if not isinstance(value, dict) or set(value) != fields or value.get("schema") != SCHEMA:
            raise ValueError("typed task goal has unsupported schema or fields")
        try:
            encoded_size = len(_canonical(value))
        except (TypeError, ValueError, RecursionError, UnicodeEncodeError) as exc:
            raise ValueError("typed task goal contains invalid JSON values") from exc
        if encoded_size > MAX_GOAL_JSON_BYTES:
            raise ValueError("typed task goal exceeds the encoded size limit")
        list_fields = ("desired_outcomes", "preservation_constraints",
                       "forbidden_changes", "ambiguity_flags")
        for name in list_fields:
            limit = 128
            if not isinstance(value[name], list) or len(value[name]) > limit:
                raise ValueError(f"typed task goal {name} must be a bounded list")
        if not isinstance(value["user_wording_refs"], list):
            raise ValueError("typed task goal user wording refs must be a list")
        try:
            return cls(
                goal_id=value["goal_id"],
                request_summary=value["request_summary"],
                desired_outcomes=tuple(GoalRequirement.from_dict(item)
                                       for item in value["desired_outcomes"]),
                preservation_constraints=tuple(GoalRequirement.from_dict(item)
                                               for item in value["preservation_constraints"]),
                forbidden_changes=tuple(GoalRequirement.from_dict(item)
                                        for item in value["forbidden_changes"]),
                resource_limits=GoalResourceLimits.from_dict(value["resource_limits"]),
                ambiguity_flags=tuple(AmbiguityFlag.from_dict(item)
                                      for item in value["ambiguity_flags"]),
                user_wording_refs=tuple(value["user_wording_refs"]),
            )
        except TypeError as exc:
            raise ValueError("typed task goal fields have invalid types") from exc

    @classmethod
    def from_json(cls, value: str) -> "KairoTaskGoal":
        if not isinstance(value, str):
            raise ValueError("typed task goal JSON is missing or exceeds the size limit")
        try:
            encoded_size = len(value.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise ValueError("typed task goal JSON must be valid UTF-8 text") from exc
        if encoded_size > MAX_GOAL_JSON_BYTES:
            raise ValueError("typed task goal JSON is missing or exceeds the size limit")
        try:
            decoded = json.loads(value, object_pairs_hook=_unique_object,
                                 parse_constant=_reject_constant)
        except (json.JSONDecodeError, RecursionError) as exc:
            raise ValueError("typed task goal JSON is invalid") from exc
        result = cls.from_dict(decoded)
        if result.to_json() != value:
            raise ValueError("typed task goal JSON must use canonical encoding")
        return result
