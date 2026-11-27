from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .ask import DEFAULT_PROTOCOL
from .question_path import Questioner

ROOT = Path(__file__).resolve().parents[1]
CASES = ("python_tool", "js_tool", "misleading")
QUESTIONS = (
    "what does this program do?",
    "does this program use the network?",
    "is this program safe?",
)


def source_hash(path: Path):
    digest = hashlib.sha256()
    for item in sorted(path.rglob("*")):
        if item.is_file():
            digest.update(str(item.relative_to(path)).encode())
            digest.update(item.read_bytes())
    return digest.hexdigest()


def main():
    base = ROOT / "tmp" / "base_question_cases"
    results = {}
    for case in CASES:
        path = base / case
        questioner = Questioner(path, DEFAULT_PROTOCOL)
        results[case] = {question: questioner.ask(question) for question in QUESTIONS}

    # Independent checks inspect the supplied source directly rather than
    # trusting Kairo's answer text.
    py_text = (base / "python_tool" / "main.py").read_text()
    misleading_text = (base / "misleading" / "main.py").read_text()
    independent_checks = {
        "python_source_contains_file_read_and_write": "open" in py_text and "write_text" in py_text,
        "misleading_source_contains_write": "write_text" in misleading_text,
        "all_safety_questions_abstain": all(results[case][QUESTIONS[2]]["status"] == "abstain" for case in CASES),
        "all_answers_scope_static_or_source_summary": all(
            results[case][QUESTIONS[0]].get("scope") == "source summary only; runtime behavior requires execution evidence"
            for case in CASES
        ),
    }
    assert all(independent_checks.values())
    receipt = {
        "experiment": "base-source-question-disjoint-generalization",
        "cases": CASES,
        "questions": QUESTIONS,
        "source_hashes": {case: source_hash(base / case) for case in CASES},
        "results": results,
        "independent_checks": independent_checks,
        "runtime_executed": False,
        "scope": "static source analysis only; no runtime or security guarantee",
        "goal_achieved": False,
    }
    out = ROOT / "verification" / "BASE_SOURCE_QUESTION_GENERALIZATION.json"
    out.write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({"report": str(out), "independent_checks": independent_checks,
                      "cases": len(CASES), "questions": len(QUESTIONS)}, sort_keys=True))


if __name__ == "__main__":
    main()
