import pytest

from kairo_interfaces import N2ShadowProposal, apply_n2_shadow
from kairo_interfaces.contracts import CanonicalResult


def proposal(**overrides):
    values = dict(candidate=("probe",), confidence=.5, model_hash="sha256:model",
                  observed_event_ids=("event-1",), hint_integrity=True)
    values.update(overrides)
    return N2ShadowProposal(**values)


def test_shadow_requires_explicit_shadow_only():
    with pytest.raises(ValueError): proposal(shadow_only=False)


def test_shadow_requires_model_and_event_provenance():
    with pytest.raises(ValueError): proposal(model_hash="")
    with pytest.raises(ValueError): proposal(observed_event_ids=())


def test_shadow_rejects_invalid_confidence():
    with pytest.raises(ValueError): proposal(confidence=1.1)
    with pytest.raises(ValueError): proposal(hint_integrity=1)


def test_shadow_rejects_mismatched_provenance_scope():
    canonical = CanonicalResult("symbolic answer", "observed", "trace-verified")
    p = proposal()
    with pytest.raises(ValueError): apply_n2_shadow(p, canonical, expected_model_hash="other")
    with pytest.raises(ValueError): apply_n2_shadow(p, canonical, expected_event_ids=("other-event",))
    assert apply_n2_shadow(p, canonical, expected_model_hash="sha256:model", expected_event_ids=("event-1",)).canonical_after == canonical


def test_shadow_application_preserves_canonical_result():
    canonical = CanonicalResult("symbolic answer", "observed", "trace-verified")
    applied = apply_n2_shadow(proposal(hint_integrity=False), canonical)
    assert applied.canonical_before == canonical
    assert applied.canonical_after == canonical
    assert applied.authority_changed is False


def test_shadow_application_rejects_authority_mutation():
    canonical = CanonicalResult("symbolic answer", "observed", "trace-verified")
    with pytest.raises(ValueError):
        from kairo_interfaces.contracts import N2ShadowApplication
        N2ShadowApplication(proposal(), canonical, CanonicalResult("neural answer", "observed", "trace-verified"))
