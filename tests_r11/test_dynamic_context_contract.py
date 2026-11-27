import pytest

from kairo_interfaces.contracts import CanonicalResult, DynamicContext, apply_context


def context(source="r0", weight=.5):
    return DynamicContext(source, (0.1, 0.2), weight, "sha256:r-model", ("event-r0",))


def test_r0_and_r1_contexts_are_bounded_and_non_authoritative():
    canonical = CanonicalResult("symbolic", "observed", "trace-verified")
    for source in ("r0", "r1"):
        applied = apply_context(context(source), canonical)
        assert applied.canonical_before == canonical
        assert applied.canonical_after == canonical
        assert applied.authority_changed is False


def test_context_rejects_unknown_source_or_invalid_weight():
    with pytest.raises(ValueError): context("n2")
    with pytest.raises(ValueError): context("r0", 1.1)
    with pytest.raises(ValueError): DynamicContext("r0", (), .5, "hash", ("event",))


def test_context_requires_provenance():
    with pytest.raises(ValueError): DynamicContext("r0", (0.1,), .5, "", ("event",))
    with pytest.raises(ValueError): DynamicContext("r0", (0.1,), .5, "hash", ())
