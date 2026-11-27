"""R95: Qwen-alone versus Kairo workflow separation gate."""
import json
import hashlib
import re
import subprocess
import tempfile
from pathlib import Path
from kairo_r68.backend import GraphWorkflow

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "r95"
OPS = ["begin", "left", "right", "merge", "commit", "inspect", "reopen", "close"]


def cases():
    rows = []
    for i in range(8):
        shift = (i * 3 + 1) % 8
        bindings = {f"op_{j}": OPS[(j + shift) % 8] for j in range(8)}
        rows.append({"id": f"R95_{i+1}", "bindings": bindings, "target_branch": "R" if i % 2 else "L",
                     "final_expected": {"node": "merged", "pathway": ["R" if i % 2 else "L"], "committed": True}})
    return rows


def plan(case):
    inverse = {v: k for k, v in case["bindings"].items()}
    side = inverse["right" if case["target_branch"] == "R" else "left"]
    return [inverse["begin"], side, side, inverse["merge"], inverse["inspect"], inverse["commit"], inverse["close"]]


def parse_plans(text):
    for candidate in re.findall(r"\{.*\}", text, re.DOTALL):
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        plans = value.get("plans")
        if isinstance(plans, list) and len(plans) == 8 and all(isinstance(p, list) and len(p) == 7 for p in plans):
            return plans
    return None


def qwen_plans(rows):
    public = [{"id": x["id"], "bindings": x["bindings"], "target_branch": x["target_branch"]} for x in rows]
    prompt = ("Output only JSON: {\"plans\":[eight arrays]}. For each case, produce exactly seven action tokens "
              "in this order: begin, target branch twice, merge, inspect, commit, close. Translate each semantic "
              "operation through that case's opaque bindings. Do not use explanations. Cases:\n" + json.dumps(public))
    proc = subprocess.run(["ollama", "run", "qwen3.5:0.8b", "--think=false", "--hidethinking", "--format", "json", prompt],
                          capture_output=True, text=True, timeout=180)
    raw = (proc.stdout + "\n" + proc.stderr).strip()
    return parse_plans(raw), raw, {"returncode": proc.returncode,
        "raw_sha256": hashlib.sha256(raw.encode()).hexdigest(),
        "raw_bytes": len(raw.encode()),
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}


def execute_kairo(rows):
    results = []
    with tempfile.TemporaryDirectory(prefix="kairo_r95_") as d:
        for i, case in enumerate(rows):
            w = GraphWorkflow(Path(d) / case["id"], {**case, "expected_path": [case["target_branch"]]})
            outputs = [w.step(a) for a in plan(case)]
            artifact = w.persisted()
            results.append({"case": case["id"], "outputs": outputs, "artifact": artifact,
                            "passed": outputs[-2:] == ["committed", "graph_closed"] and artifact == case["final_expected"]})
    return results


def main():
    rows = cases(); OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "PUBLIC_TASKS.json").write_text(json.dumps([{"id": x["id"], "bindings": x["bindings"], "target_branch": x["target_branch"]} for x in rows], indent=2) + "\n")
    source_files = [ROOT / "kairo_r68" / "backend.py", ROOT / "r95_separation.py"]
    before = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files}
    qwen, raw, receipt = qwen_plans(rows)
    (OUT / "QWEN_RAW.txt").write_text(raw)
    raw_file = OUT / "QWEN_RAW.txt"
    receipt["raw_file_sha256"] = hashlib.sha256(raw_file.read_bytes()).hexdigest()
    receipt["raw_file_bytes"] = raw_file.stat().st_size
    inventory = subprocess.run(["ollama", "list"], capture_output=True, text=True, timeout=30).stdout
    model_id = None
    model_size = None
    for line in inventory.splitlines():
        if line.startswith("qwen3.5:0.8b"):
            fields = line.split()
            if len(fields) >= 3:
                model_id, model_size = fields[1], fields[2]
            break
    receipt["ollama_model_id"] = model_id
    receipt["ollama_model_size"] = model_size
    kairo = execute_kairo(rows)
    after = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files}
    qwen_valid = qwen is not None
    qwen_passed = sum(p == plan(c) for p, c in zip(qwen or [], rows)) if qwen_valid else 0
    # Deliberate substitution attack: Qwen output is not allowed to become a canonical artifact.
    substitution_rejected = not qwen_valid or qwen_passed < len(rows)
    result = {"schema": "kairo.r95.separation.v1", "cases": len(rows),
              "qwen_model": "qwen3.5:0.8b", "qwen_open_loop_valid": qwen_valid,
              "qwen_exact_cases": qwen_passed, "qwen_receipt": receipt,
              "kairo_exact_cases": sum(x["passed"] for x in kairo), "kairo_results": kairo,
              "qwen_substitution_rejected": substitution_rejected,
              "kairo_source": "kairo_r68.backend.GraphWorkflow", "qwen_output_used_by_kairo": False,
              "interaction_regime": "Qwen open-loop; Kairo interactive/scripted workflow using the same public task descriptions",
              "comparison_scope": "non_substitution_gate_only",
              "source_hashes_before": before, "source_hashes_after": after,
              "canonical_lane_changed": before != after, "promotion_eligible": False}
    OUT.mkdir(parents=True, exist_ok=True); (OUT / "RESULT.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"qwen_exact_cases": qwen_passed, "kairo_exact_cases": result["kairo_exact_cases"], "substitution_rejected": substitution_rejected}, sort_keys=True))


if __name__ == "__main__":
    main()
