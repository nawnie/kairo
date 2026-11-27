"""Bounded P5 Twin-Kairo population/blackboard acceptance audit."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile

from kairo_assistant.population import PeerProposal, VerifiedBlackboard


ROOT = Path(__file__).resolve().parent
RECEIPT = ROOT / "verification" / "AUDIT_P5_POPULATION_INFRASTRUCTURE_20260914.json"


def main() -> None:
    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="kairo_p5_population_") as raw:
        base = Path(raw)
        board_a = VerifiedBlackboard(base / "a", "kairo-a")
        board_b = VerifiedBlackboard(base / "b", "kairo-b")
        proposal = PeerProposal.make("kairo-a", "bounded-peer-proposal", ("receipt-a.json",))

        board_b.receive(proposal)
        received = board_b.snapshot()["proposals"]
        checks["isolated_state_stores"] = (
            board_a.snapshot()["proposals"] == []
            and len(received) == 1
            and received[0]["proposal_id"] == proposal.proposal_id
            and received[0]["sender"] == proposal.sender
            and received[0]["claim"] == proposal.claim
            and tuple(received[0]["evidence_refs"]) == proposal.evidence_refs
            and received[0]["status"] == proposal.status
        )
        checks["peer_claim_stays_unverified"] = (
            board_b.snapshot()["peer_claims_are_evidence"] is False
            and board_b.snapshot()["verified"] == []
        )

        board_b.record_communication("kairo-a", "reply_sent", 17, direction="outbound")
        disagreement = board_b.record_disagreement(
            proposal.proposal_id, "bounded-peer-proposal", "local-counterclaim", "independent check differs"
        )
        checks["communication_and_disagreement_accounted"] = (
            board_b.snapshot()["communication_totals"]["messages"] == 2
            and board_b.snapshot()["communication_totals"]["outbound_messages"] == 1
            and disagreement["status"] == "unresolved_conflict"
        )

        verified = board_b.verify(proposal.proposal_id, "independent-auditor", "audit-b.json")
        checks["independent_verification_required"] = (
            verified["status"] == "verified_evidence"
            and board_b.snapshot()["peer_claims_are_evidence"] is False
        )
        restored_b = VerifiedBlackboard(base / "b", "kairo-b")
        checks["checkpoint_reload_preserves_state"] = (
            restored_b.snapshot()["verified"] == [verified]
            and restored_b.snapshot()["disagreements"] == [disagreement]
        )

        export = board_b.export_verified(base / "verified.json")
        board_c = VerifiedBlackboard(base / "c", "kairo-c")
        imported = board_c.import_verified(export)
        checks["verified_export_import_has_provenance"] = (
            imported == 1
            and board_c.snapshot()["verified"] == []
            and board_c.snapshot()["inherited"][0]["status"] == "inherited_knowledge"
            and board_c.snapshot()["inherited"][0]["source_instance_id"] == "kairo-b"
        )

        tampered = dict(export)
        tampered["verified"] = [{**export["verified"][0], "evidence_ref": "tampered.json"}]
        try:
            board_c.import_verified(tampered)
        except ValueError as exc:
            checks["tamper_rejected"] = "hash mismatch" in str(exc)
        else:
            checks["tamper_rejected"] = False

        checks["conflict_marker_retained"] = (
            restored_b.snapshot()["disagreements"][0]["status"] == "unresolved_conflict"
        )
        receipt = {
            "schema": "kairo.p5.population.infrastructure.audit.v1",
            "checks": checks,
            "all_checks_passed": all(checks.values()),
            "proposal_id": proposal.proposal_id,
            "verified_record_sha256": hashlib.sha256(
                json.dumps(verified, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            "promotion_authorized": False,
            "finding": (
                "Bounded Twin-Kairo population primitives preserve isolated state, proposal status, "
                "independent verification, conflict markers, provenance, and communication accounting."
            ),
        }
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"all_checks_passed": receipt["all_checks_passed"], "checks": len(checks), "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__":
    main()
