"""Independent audit of one bounded Kairo-on-Kairo dogfood cycle."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "verification" / "AUDIT_P6_BENCHMARK_CUSTODY_20260914.json"
DOGFOOD = ROOT / "results" / "assistant_v01" / "DOGFOOD_RECEIPT_P6_20260914.json"
STATE = ROOT / "tmp" / "p7-dogfood-p6-state" / "state.json"
EVENTS = ROOT / "tmp" / "p7-dogfood-p6-state" / "events.jsonl"
CYCLE2 = ROOT / "tmp" / "p7-dogfood-p6-cycle2.json"
RECEIPT = ROOT / "verification" / "AUDIT_P7_DOGFOOD_P6_20260914.json"


def main() -> None:
    source_hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    dogfood = json.loads(DOGFOOD.read_text(encoding="utf-8"))
    state = json.loads(STATE.read_text(encoding="utf-8"))
    events = [json.loads(line) for line in EVENTS.read_text(encoding="utf-8").splitlines() if line.strip()]
    cycle2 = json.loads(CYCLE2.read_text(encoding="utf-8"))
    first = events[0] if events else {}
    checks = {
        "source_hash_matches_dogfood": dogfood.get("source_sha256") == source_hash,
        "source_hash_matches_state": state.get("known_files", {}).get(str(SOURCE)) == source_hash,
        "receipt_was_observed_and_triaged": dogfood.get("status") == "observed_and_triaged" and dogfood.get("verified") is False,
        "event_is_receipt_added": first.get("event_type") == "receipt_added" and first.get("classification") == "observation" and dogfood.get("triaged_item", {}).get("status") == "triaged",
        "event_linkage_is_consistent": first.get("payload", {}).get("sha256") == source_hash and dogfood.get("triaged_item", {}).get("event_id") == first.get("event_id"),
        "restart_preserves_event_identity": cycle2.get("event_count") == 1 and cycle2.get("last_event_id") == first.get("event_id"),
        "restart_does_not_retriage": cycle2.get("triaged_item") is None and cycle2.get("queue") == [],
        "assistant_returns_to_sleep": cycle2.get("mode") == "SLEEP" and cycle2.get("waiting_reason") == "no_work",
    }
    receipt = {
        "schema": "kairo.p7.dogfood.audit.v1",
        "checks": checks,
        "all_checks_passed": all(checks.values()),
        "source_path": str(SOURCE),
        "source_sha256": source_hash,
        "event_id": first.get("event_id"),
        "verified": False,
        "promotion_authorized": False,
        "finding": "A bounded Kairo assistant cycle observed and triaged a real project receipt, then restarted without duplicate work; this is observation evidence, not independent verification or promotion.",
    }
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"all_checks_passed": receipt["all_checks_passed"], "checks": len(checks), "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__":
    main()
