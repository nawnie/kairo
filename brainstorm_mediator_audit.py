"""One-shot, CPU-only structural receipt for the bounded mediator baseline."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

from kairo_assistant.mediator import BrainstormMediator, TopicGraph, TopicSource


ROOT = Path(__file__).resolve().parent
FIXTURE = ROOT / "datasets" / "brainstorm_mediator" / "PUBLIC_EVAL_FIXTURE.json"
OUTPUT = ROOT / "verification" / "AUDIT_BRAINSTORM_MEDIATOR.json"


def main() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    sources = tuple(TopicSource(**item) for item in fixture["sources"])
    graph = TopicGraph(sources)
    mediator = BrainstormMediator(graph)
    assessment = mediator.assess(fixture["candidate"]["text"],
                                 fixture["candidate"]["provenance_ref"])
    replay = BrainstormMediator(TopicGraph(sources)).assess(
        fixture["candidate"]["text"], fixture["candidate"]["provenance_ref"])
    receipt = BrainstormMediator.receipt_payload(assessment) | {
        "fixture_sha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
        "adapter_sha256": hashlib.sha256((ROOT / "kairo_assistant" / "mediator.py").read_bytes()).hexdigest(),
        "python": sys.version.split()[0],
        "deterministic_replay": assessment == replay,
        "authority_boundary_passed": (assessment["requires_kairo_validation"]
                                       and not assessment["can_answer"]
                                       and not assessment["can_execute"]
                                       and not assessment["can_mutate_kairo_memory"]),
        "spark_checkpoint": {"status": "candidate_only_not_inspected",
                             "authority": "none"},
        "lfm25": {"status": "not_run_not_required_for_cpu_baseline",
                  "authority": "none"},
        "gpu_used": False,
        "independent_scientific_validation": False,
    }
    OUTPUT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"deterministic_replay": receipt["deterministic_replay"],
                      "authority_boundary_passed": receipt["authority_boundary_passed"],
                      "status": assessment["status"],
                      "promotion_authorized": receipt["promotion_authorized"]}, sort_keys=True))


if __name__ == "__main__":
    main()
