"""Evidence-safe interfaces for future S/N/R integration.

R0/R1 and N1 can suggest context or proposals. Only the symbolic path and
fresh verification can create the immutable canonical result.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


KAIRO_ROLE = "conscious"
QWEN_ROLE = "subconscious"


@dataclass(frozen=True)
class DynamicContext:
    source: str
    features: tuple[float, ...]
    weight: float
    model_hash: str
    observed_event_ids: tuple[str, ...]

    def __post_init__(self):
        if self.source not in {"r0", "r1"}: raise ValueError("unknown dynamic-context source")
        if not 0.0 <= self.weight <= 1.0: raise ValueError("context weight outside [0,1]")
        if not self.features: raise ValueError("bounded context features are required")
        if not self.model_hash or not self.observed_event_ids: raise ValueError("context provenance is required")


@dataclass(frozen=True)
class NeuralProposal:
    candidate: tuple[str, ...]
    confidence: float
    source: str = "n1"

    def __post_init__(self):
        if self.source != "n1": raise ValueError("neural proposal source must be n1")
        if not 0.0 <= self.confidence <= 1.0: raise ValueError("proposal confidence outside [0,1]")


@dataclass(frozen=True)
class QwenAdvisory:
    """Subconscious Qwen suggestion; provenance-bound and never canonical."""
    candidate: tuple[str, ...]
    confidence: float
    model_id: str
    prompt_sha256: str
    transcript_sha256: str
    shadow_only: bool = True
    role: str = QWEN_ROLE

    def __post_init__(self):
        if not self.shadow_only: raise ValueError("Qwen advice must remain shadow-only")
        if self.role != QWEN_ROLE: raise ValueError("Qwen role must remain subconscious")
        if not 0.0 <= self.confidence <= 1.0: raise ValueError("Qwen confidence outside [0,1]")
        if not self.model_id or not self.prompt_sha256 or not self.transcript_sha256:
            raise ValueError("Qwen provenance is required")


@dataclass(frozen=True)
class N2ShadowProposal:
    """Optional N2 suggestion; it can be logged but never becomes canonical."""
    candidate: tuple[str, ...]
    confidence: float
    model_hash: str
    observed_event_ids: tuple[str, ...]
    hint_integrity: bool
    shadow_only: bool = True

    def __post_init__(self):
        if not self.shadow_only: raise ValueError("N2 proposals must remain shadow-only")
        if not 0.0 <= self.confidence <= 1.0: raise ValueError("proposal confidence outside [0,1]")
        if not isinstance(self.hint_integrity, bool): raise ValueError("hint_integrity must be boolean")
        if not self.model_hash or not self.observed_event_ids: raise ValueError("N2 provenance is required")


@dataclass(frozen=True)
class CanonicalResult:
    answer: Any
    evidence_status: str
    verification_class: str
    locked: bool = True

    def __post_init__(self):
        if not self.locked: raise ValueError("canonical result must be locked")


@dataclass(frozen=True)
class ContextApplication:
    context: DynamicContext
    proposal: NeuralProposal | None
    canonical_before: CanonicalResult
    canonical_after: CanonicalResult
    authority_changed: bool = False

    def __post_init__(self):
        if self.canonical_before != self.canonical_after or self.authority_changed:
            raise ValueError("context application cannot change canonical authority")


def apply_context(context, canonical, proposal=None):
    """Attach bounded context/proposal metadata without changing the result."""
    return ContextApplication(context, proposal, canonical, canonical)


def apply_qwen_advisory(advisory, canonical):
    """Attach Qwen advice without allowing authority or answer mutation."""
    if not advisory.shadow_only:
        raise ValueError("Qwen advice cannot be canonical")
    return ContextApplication(
        DynamicContext("r0", (advisory.confidence,), 0.0, advisory.model_id, (advisory.transcript_sha256,)),
        None, canonical, canonical,
    )


@dataclass(frozen=True)
class N2ShadowApplication:
    proposal: N2ShadowProposal
    canonical_before: CanonicalResult
    canonical_after: CanonicalResult
    authority_changed: bool = False

    def __post_init__(self):
        if self.canonical_before != self.canonical_after or self.authority_changed:
            raise ValueError("N2 shadow application cannot change canonical authority")


def apply_n2_shadow(proposal, canonical, expected_model_hash=None, expected_event_ids=None):
    if expected_model_hash is not None and proposal.model_hash != expected_model_hash:
        raise ValueError("N2 model provenance mismatch")
    if expected_event_ids is not None and proposal.observed_event_ids != tuple(expected_event_ids):
        raise ValueError("N2 event provenance mismatch")
    return N2ShadowApplication(proposal, canonical, canonical)
