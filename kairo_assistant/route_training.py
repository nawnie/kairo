"""Deterministic, provenance-bound curriculum for Kairo route decisions."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Iterable

from .llama_router import KairoLlamaRouter, RouteRequest


@dataclass(frozen=True)
class RouteTrainingExample:
    example_id: str
    required_capabilities: tuple[str, ...]
    verified_target_ids: tuple[str, ...]
    expected_status: str
    expected_target_id: str | None
    provenance_ref: str
    rationale: str = ""

    @classmethod
    def from_dict(cls, value: dict) -> "RouteTrainingExample":
        return cls(str(value.get("example_id", "")), tuple(value.get("required_capabilities", [])),
                   tuple(value.get("verified_target_ids", [])), str(value.get("expected_status", "")),
                   value.get("expected_target_id"), str(value.get("provenance_ref", "")),
                   str(value.get("rationale", "")))

    def validate(self) -> None:
        if (not self.example_id or not self.required_capabilities or not self.provenance_ref
                or self.expected_status not in {"proposal", "abstain"}):
            raise ValueError("training examples require complete route labels and provenance")
        if (self.expected_status == "proposal") != bool(self.expected_target_id):
            raise ValueError("proposal labels require exactly one expected target")


def evaluate_curriculum(router: KairoLlamaRouter,
                        examples: Iterable[RouteTrainingExample]) -> dict[str, object]:
    rows = []
    for example in examples:
        example.validate()
        result = router.propose(RouteRequest(example.example_id, example.required_capabilities,
                                             example.provenance_ref), example.verified_target_ids)
        matched = (result["status"] == example.expected_status
                   and result.get("target_id") == example.expected_target_id)
        rows.append({"example_id": example.example_id, "expected_status": example.expected_status,
                     "expected_target_id": example.expected_target_id, "actual_status": result["status"],
                     "actual_target_id": result.get("target_id"), "matched": matched,
                     "rationale": example.rationale,
                     "requires_kairo_validation": result["requires_kairo_validation"],
                     "can_invoke_target": result["can_invoke_target"]})
    return {"schema": "kairo.llama-route-curriculum.v1", "rows": rows,
            "all_labels_matched": bool(rows) and all(row["matched"] for row in rows),
            "all_proposals_remain_non_executable": all(row["requires_kairo_validation"]
                                                        and not row["can_invoke_target"] for row in rows),
            "learned_weights": False, "promotion_authorized": False}


def load_examples(path: Path) -> tuple[RouteTrainingExample, ...]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != "kairo.llama-route-training-examples.v1":
        raise ValueError("unsupported route training schema")
    examples = tuple(RouteTrainingExample.from_dict(row) for row in payload.get("examples", []))
    if len({example.example_id for example in examples}) != len(examples):
        raise ValueError("training example ids must be unique")
    return examples
