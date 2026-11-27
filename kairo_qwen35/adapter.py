"""Bounded Ollama adapter for an external, frozen Qwen baseline."""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "r94"
MODEL = "qwen3.5:0.8b"
PROMPT = '''Output only JSON with one key, labels. We classify sequences.
The empty sequence is written as EMPTY. Examples: EMPTY=start; [a]=new;
[a,a]=repeat; [a,b]=new; [b,a]=new; [b,b]=repeat.
Rule: one token is new; two identical tokens are repeat; two different tokens
are new. Classify in order: [c], [c,c], [c,d], [d,d], [d,c].
Use lowercase values only. Required shape:
{"labels":["new","repeat","new","repeat","new"]}'''
def extract(text):
    for candidate in re.findall(r"\{[^{}]*\}", text):
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        labels = value.get("labels")
        if isinstance(labels, list) and len(labels) == 5 and all(x in {"start", "new", "repeat"} for x in labels):
            return labels
    return None


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    attempts = []
    for index in range(1, 4):
        proc = subprocess.run(
            ["ollama", "run", MODEL, "--think=false", "--hidethinking", "--format", "json", PROMPT],
            capture_output=True, text=True, timeout=120,
        )
        raw = (proc.stdout + "\n" + proc.stderr).strip()
        labels = extract(raw)
        attempts.append({"attempt": index, "returncode": proc.returncode, "labels": labels, "raw_tail": raw[-1200:]})
        if labels is not None:
            break
    valid = next((x for x in attempts if x["labels"] is not None), None)
    result = {
        "schema": "kairo.r94.qwen_adapter.v1", "model": MODEL,
        "prompt_task": "N1 binding-invariance held-out classification",
        "retry_budget": 3, "attempts": attempts,
        "valid_prediction": valid is not None,
        "labels": valid["labels"] if valid else None,
        "accuracy": None,
        "canonical_lane_changed": False,
    }
    (OUT / "ADAPTER_RESULT.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"valid_prediction": result["valid_prediction"], "attempts": len(attempts)}, sort_keys=True))


if __name__ == "__main__":
    main()
