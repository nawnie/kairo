"""Isolated population primitives: peer claims stay proposals until verified."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from typing import Any


@dataclass(frozen=True)
class PeerProposal:
    proposal_id: str
    sender: str
    claim: str
    evidence_refs: tuple[str, ...]
    status: str = "proposal"

    @classmethod
    def make(cls, sender: str, claim: str, evidence_refs: tuple[str, ...] = ()) -> "PeerProposal":
        raw = json.dumps([sender, claim, evidence_refs], separators=(",", ":"), sort_keys=True)
        return cls("proposal-" + sha256(raw.encode()).hexdigest()[:20], sender, claim, evidence_refs)


class CommunicationLedger:
    """Durable, idempotent accounting for peer traffic; content is not evidence."""

    def __init__(self, path: Path, instance_id: str) -> None:
        self.path = path
        self.instance_id = instance_id
        self.path.mkdir(parents=True, exist_ok=True)
        self.records: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        source = self.path / "communication.json"
        if source.exists():
            self.records = list(json.loads(source.read_text(encoding="utf-8")).get("records", []))

    def _save(self) -> None:
        destination = self.path / "communication.json"
        payload = json.dumps({"instance_id": self.instance_id, "records": self.records},
                             indent=2, sort_keys=True) + "\n"
        fd, temporary = tempfile.mkstemp(prefix="communication.", suffix=".tmp", dir=self.path)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def record(self, sender: str, receiver: str, message_type: str,
               payload_bytes: int, request_id: str) -> dict[str, Any]:
        if not sender or not receiver or sender == receiver:
            raise ValueError("communication endpoints must be distinct and non-empty")
        if not message_type or payload_bytes < 0 or not request_id:
            raise ValueError("communication record is incomplete")
        raw = json.dumps([sender, receiver, message_type, payload_bytes, request_id],
                         separators=(",", ":"), sort_keys=True)
        record = {"record_id": "message-" + sha256(raw.encode()).hexdigest()[:20],
                  "sender": sender, "receiver": receiver, "message_type": message_type,
                  "payload_bytes": payload_bytes, "request_id": request_id}
        existing = next((item for item in self.records
                         if item.get("record_id") == record["record_id"]), None)
        if existing is not None:
            return dict(existing)
        self.records.append(record)
        self._save()
        return dict(record)

    def snapshot(self) -> dict[str, Any]:
        return {"instance_id": self.instance_id, "records": list(self.records),
                "message_count": len(self.records),
                "payload_bytes": sum(int(item.get("payload_bytes", 0)) for item in self.records)}


class DisagreementDetector:
    """Persist contradictions without resolving or promoting either peer claim."""

    def __init__(self, path: Path, instance_id: str) -> None:
        self.path = path
        self.instance_id = instance_id
        self.path.mkdir(parents=True, exist_ok=True)
        self.observations: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        source = self.path / "disagreements.json"
        if source.exists():
            data = json.loads(source.read_text(encoding="utf-8"))
            self.observations = list(data.get("observations", []))

    def _save(self) -> None:
        destination = self.path / "disagreements.json"
        payload = json.dumps({"instance_id": self.instance_id,
                              "observations": self.observations},
                             indent=2, sort_keys=True) + "\n"
        fd, temporary = tempfile.mkstemp(prefix="disagreements.", suffix=".tmp", dir=self.path)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def observe(self, claim_key: str, value: str, source_instance_id: str,
                evidence_ref: str = "") -> dict[str, Any]:
        if not claim_key or not value or not source_instance_id:
            raise ValueError("disagreement observation is incomplete")
        record = {"claim_key": claim_key, "value": value,
                  "source_instance_id": source_instance_id, "evidence_ref": evidence_ref}
        if record not in self.observations:
            self.observations.append(record)
            self._save()
        values = {item["value"] for item in self.observations
                  if item.get("claim_key") == claim_key}
        return {"claim_key": claim_key, "status": "unresolved_conflict"
                if len(values) > 1 else "consistent", "values": sorted(values)}

    def snapshot(self) -> dict[str, Any]:
        conflicts: list[dict[str, Any]] = []
        for key in sorted({item.get("claim_key") for item in self.observations}):
            values = sorted({item["value"] for item in self.observations
                             if item.get("claim_key") == key})
            if len(values) > 1:
                conflicts.append({"claim_key": key, "values": values,
                                  "status": "unresolved_conflict"})
        return {"instance_id": self.instance_id, "observations": list(self.observations),
                "disagreements": conflicts, "peer_claims_are_evidence": False}


class VerifiedBlackboard:
    """A local verified-evidence store; it never promotes peer claims directly."""

    def __init__(self, path: Path, instance_id: str) -> None:
        self.path = path
        self.instance_id = instance_id
        self.path.mkdir(parents=True, exist_ok=True)
        self.proposals: list[dict[str, Any]] = []
        self.verified: list[dict[str, Any]] = []
        self.inherited: list[dict[str, Any]] = []
        self.communication: list[dict[str, Any]] = []
        self.disagreements: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        p = self.path / "blackboard.json"
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            self.proposals = list(data.get("proposals", []))
            self.verified = list(data.get("verified", []))
            self.inherited = list(data.get("inherited", []))
            self.communication = list(data.get("communication", []))
            self.disagreements = list(data.get("disagreements", []))

    def _save(self) -> None:
        destination = self.path / "blackboard.json"
        payload = json.dumps({"instance_id": self.instance_id, "proposals": self.proposals,
                              "verified": self.verified, "inherited": self.inherited,
                              "communication": self.communication,
                              "disagreements": self.disagreements},
                             indent=2, sort_keys=True) + "\n"
        fd, temporary = tempfile.mkstemp(prefix="blackboard.", suffix=".tmp", dir=self.path)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def receive(self, proposal: PeerProposal) -> None:
        if proposal.sender == self.instance_id:
            raise ValueError("peer proposal must come from another instance")
        encoded_size = len(json.dumps(asdict(proposal), sort_keys=True,
                                      separators=(",", ":")).encode("utf-8"))
        self.record_communication(proposal.sender, "proposal_received", encoded_size)
        if not any(x["proposal_id"] == proposal.proposal_id for x in self.proposals):
            self.proposals.append(asdict(proposal))
            self._save()

    def record_communication(self, peer_id: str, message_type: str, byte_count: int,
                             direction: str = "inbound") -> dict[str, Any]:
        """Persist bounded communication accounting without treating messages as evidence."""
        if not peer_id or peer_id == self.instance_id:
            raise ValueError("communication must identify another instance")
        if not message_type or direction not in {"inbound", "outbound"} or byte_count < 0:
            raise ValueError("invalid communication record")
        record = {"peer_id": peer_id, "message_type": message_type,
                  "direction": direction, "byte_count": int(byte_count)}
        self.communication.append(record)
        self._save()
        return dict(record)

    def record_disagreement(self, proposal_id: str, peer_claim: str, local_claim: str,
                            reason: str) -> dict[str, Any]:
        """Retain an explicit conflict; disagreement never promotes a peer claim."""
        if not proposal_id or not reason or peer_claim == local_claim:
            raise ValueError("a disagreement requires distinct claims and a reason")
        record = {"proposal_id": proposal_id, "peer_claim": peer_claim,
                  "local_claim": local_claim, "reason": reason,
                  "status": "unresolved_conflict"}
        if record not in self.disagreements:
            self.disagreements.append(record)
            self._save()
        return dict(record)

    def verify(self, proposal_id: str, verifier: str, evidence_ref: str) -> dict[str, Any]:
        if not verifier or verifier == self.instance_id:
            raise ValueError("verification must be independent of the receiving instance")
        match = next((x for x in self.proposals if x["proposal_id"] == proposal_id), None)
        if match is None:
            raise KeyError(proposal_id)
        existing = next((x for x in self.verified
                         if x["proposal_id"] == proposal_id
                         and x["verifier"] == verifier
                         and x["evidence_ref"] == evidence_ref), None)
        if existing is not None:
            return dict(existing)
        record = {"proposal_id": proposal_id, "verifier": verifier, "evidence_ref": evidence_ref,
                  "status": "verified_evidence"}
        self.verified.append(record)
        match["status"] = "verified_separately"
        self._save()
        return record

    def snapshot(self) -> dict[str, Any]:
        totals = {"messages": len(self.communication),
                  "bytes": sum(int(x["byte_count"]) for x in self.communication),
                  "inbound_messages": sum(x["direction"] == "inbound" for x in self.communication),
                  "outbound_messages": sum(x["direction"] == "outbound" for x in self.communication)}
        return {"instance_id": self.instance_id, "proposals": list(self.proposals),
                "verified": list(self.verified), "inherited": list(self.inherited),
                "communication": list(self.communication),
                "communication_totals": totals,
                "disagreements": list(self.disagreements),
                "peer_claims_are_evidence": False}

    def export_verified(self, destination: Path) -> dict[str, Any]:
        """Export only independently verified records with explicit provenance."""
        verified = list(self.verified)
        payload_hash = sha256(json.dumps(verified, sort_keys=True,
                                          separators=(",", ":")).encode()).hexdigest()
        bundle = {
            "schema": "kairo.verified-evidence-export.v1",
            "source_instance_id": self.instance_id,
            "verified": verified,
            "payload_sha256": payload_hash,
            "proposals_excluded": True,
        }
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix="verified-export.", suffix=".tmp", dir=destination.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(bundle, indent=2, sort_keys=True) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return bundle

    def import_verified(self, bundle: dict[str, Any]) -> int:
        """Import verified records as inherited knowledge, never local evidence."""
        if bundle.get("schema") != "kairo.verified-evidence-export.v1":
            raise ValueError("unsupported verified-evidence export")
        source = bundle.get("source_instance_id")
        if not source or source == self.instance_id or bundle.get("proposals_excluded") is not True:
            raise ValueError("invalid or self-originated verified-evidence export")
        expected_hash = sha256(json.dumps(bundle.get("verified", []), sort_keys=True,
                                          separators=(",", ":")).encode()).hexdigest()
        if bundle.get("payload_sha256") != expected_hash:
            raise ValueError("verified-evidence export hash mismatch")
        imported = 0
        for record in bundle.get("verified", []):
            if (record.get("status") != "verified_evidence"
                    or not record.get("proposal_id")
                    or not record.get("verifier")
                    or not record.get("evidence_ref")):
                raise ValueError("verified-evidence export contains an invalid record")
            inherited = dict(record)
            inherited["source_instance_id"] = source
            prior = next((item for item in self.inherited
                          if item.get("proposal_id") == inherited.get("proposal_id")), None)
            if prior is not None and (prior.get("verifier") != inherited.get("verifier")
                                      or prior.get("evidence_ref") != inherited.get("evidence_ref")):
                inherited["status"] = "unresolved_conflict"
                self.record_disagreement(inherited["proposal_id"],
                                         f"{inherited['verifier']}:{inherited['evidence_ref']}",
                                         f"{prior['verifier']}:{prior['evidence_ref']}",
                                         "conflicting inherited verification provenance")
            else:
                inherited["status"] = "inherited_knowledge"
            if inherited not in self.inherited:
                self.inherited.append(inherited)
                imported += 1
        if imported:
            self._save()
        return imported
