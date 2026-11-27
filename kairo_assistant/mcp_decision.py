"""Signed, short-lived decisions for Kairo-owned MCP skill steps.

Receipt signing records a decision already made and checked by Kairo-S; signing
does not itself decide that an action is appropriate. Secret keys must stay in
the Kairo-S authority process and are supplied by its caller, never stored here.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import hmac
import json
import math
import re
from types import MappingProxyType
from typing import Literal, Mapping, Protocol


_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
MAX_RECEIPT_TTL_SECONDS = 120


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _identifier(value: object, label: str) -> None:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise ValueError(f"{label} must be a short stable identifier")


def _digest(value: object, label: str) -> None:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise ValueError(f"{label} must be a lowercase SHA-256 digest")


def _finite_number(value: object, label: str) -> None:
    if type(value) not in {int, float} or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")


@dataclass(frozen=True)
class KairoDecisionReceipt:
    """A signed authorization for one exact skill step and observed context."""

    schema: Literal["kairo.skill-decision-receipt.v3"]
    issuer: Literal["kairo_s"]
    key_id: str
    decision_id: str
    request_id: str
    run_id: str
    decision: Literal["allow"]
    goal_sha256: str
    goal_skill_binding_sha256: str
    contract_sha256: str
    skill_id: str
    skill_version: str
    step_id: str
    server_id: str
    server_identity_sha256: str
    tool_name: str
    tool_schema_sha256: str
    arguments_sha256: str
    policy_sha256: str
    observation_sha256: str
    decision_basis_sha256: str
    issued_at: float
    expires_at: float
    signature_sha256: str

    def __post_init__(self) -> None:
        if self.schema != "kairo.skill-decision-receipt.v3" or self.issuer != "kairo_s":
            raise ValueError("unsupported Kairo decision receipt schema or issuer")
        if self.decision != "allow":
            raise ValueError("only positive, explicit Kairo decisions authorize a skill step")
        for label, value in (("receipt key id", self.key_id),
                             ("decision id", self.decision_id),
                             ("request id", self.request_id),
                             ("run id", self.run_id),
                             ("skill id", self.skill_id),
                             ("skill version", self.skill_version),
                             ("step id", self.step_id),
                             ("server id", self.server_id),
                             ("tool name", self.tool_name)):
            _identifier(value, label)
        for label, value in (("goal hash", self.goal_sha256),
                             ("goal-skill binding hash", self.goal_skill_binding_sha256),
                             ("contract hash", self.contract_sha256),
                             ("server identity hash", self.server_identity_sha256),
                             ("tool schema hash", self.tool_schema_sha256),
                             ("arguments hash", self.arguments_sha256),
                             ("policy hash", self.policy_sha256),
                             ("observation hash", self.observation_sha256),
                             ("decision basis hash", self.decision_basis_sha256),
                             ("receipt signature", self.signature_sha256)):
            _digest(value, label)
        _finite_number(self.issued_at, "receipt issue time")
        _finite_number(self.expires_at, "receipt expiry")
        ttl = self.expires_at - self.issued_at
        if ttl <= 0 or ttl > MAX_RECEIPT_TTL_SECONDS:
            raise ValueError(f"receipt lifetime must be positive and at most {MAX_RECEIPT_TTL_SECONDS} seconds")

    def signed_payload(self) -> bytes:
        payload = asdict(self)
        payload.pop("signature_sha256")
        return _canonical(payload)

    def fingerprint(self) -> str:
        return sha256(_canonical(asdict(self))).hexdigest()

    def to_json(self) -> str:
        return _canonical(asdict(self)).decode("utf-8")

    @classmethod
    def sign(cls, *, key_id: str, signing_key: bytes, decision_id: str,
             request_id: str, run_id: str, goal_sha256: str,
             goal_skill_binding_sha256: str, contract_sha256: str,
             skill_id: str, skill_version: str, step_id: str, server_id: str,
             server_identity_sha256: str, tool_name: str,
             tool_schema_sha256: str, arguments_sha256: str,
             policy_sha256: str, observation_sha256: str,
             decision_basis_sha256: str, issued_at: float,
             expires_at: float) -> KairoDecisionReceipt:
        """Sign a decision after Kairo-S has checked every supplied binding."""
        if not isinstance(signing_key, bytes) or len(signing_key) < 32:
            raise ValueError("Kairo-S signing key must contain at least 32 bytes")
        payload = {
            "schema": "kairo.skill-decision-receipt.v3",
            "issuer": "kairo_s",
            "key_id": key_id,
            "decision_id": decision_id,
            "request_id": request_id,
            "run_id": run_id,
            "decision": "allow",
            "goal_sha256": goal_sha256,
            "goal_skill_binding_sha256": goal_skill_binding_sha256,
            "contract_sha256": contract_sha256,
            "skill_id": skill_id,
            "skill_version": skill_version,
            "step_id": step_id,
            "server_id": server_id,
            "server_identity_sha256": server_identity_sha256,
            "tool_name": tool_name,
            "tool_schema_sha256": tool_schema_sha256,
            "arguments_sha256": arguments_sha256,
            "policy_sha256": policy_sha256,
            "observation_sha256": observation_sha256,
            "decision_basis_sha256": decision_basis_sha256,
            "issued_at": issued_at,
            "expires_at": expires_at,
        }
        provisional = cls(**payload, signature_sha256="0" * 64)
        signature = hmac.new(signing_key, provisional.signed_payload(), sha256).hexdigest()
        return cls(**payload, signature_sha256=signature)


class KairoDecisionReceiptVerifier(Protocol):
    """Trust anchor configured by Kairo-S; absence must deny skill permits."""

    def verify(self, receipt: KairoDecisionReceipt) -> bool:
        ...


class HmacKairoDecisionReceiptVerifier:
    """Verify receipts using trusted Kairo-S keys supplied by the caller."""

    def __init__(self, trusted_keys: Mapping[str, bytes]) -> None:
        copied: dict[str, bytes] = {}
        for key_id, key in trusted_keys.items():
            _identifier(key_id, "trusted key id")
            if not isinstance(key, bytes) or len(key) < 32:
                raise ValueError("trusted Kairo-S keys must contain at least 32 bytes")
            copied[key_id] = key
        if not copied:
            raise ValueError("at least one trusted Kairo-S key is required")
        self._trusted_keys = MappingProxyType(copied)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(trusted_key_ids={tuple(self._trusted_keys)})"

    def verify(self, receipt: KairoDecisionReceipt) -> bool:
        if not isinstance(receipt, KairoDecisionReceipt):
            return False
        key = self._trusted_keys.get(receipt.key_id)
        if key is None:
            return False
        expected = hmac.new(key, receipt.signed_payload(), sha256).hexdigest()
        return hmac.compare_digest(expected, receipt.signature_sha256)
