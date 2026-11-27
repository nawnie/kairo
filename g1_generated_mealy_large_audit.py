"""Independent exhaustive audit for the larger generated Mealy run."""
from __future__ import annotations

import itertools
import json
import hashlib
import os
from pathlib import Path
from kairo_r11.model import Model

ROOT = Path(__file__).resolve().parent
RESULT = ROOT / "results" / os.environ.get("G1_MEALY_LARGE_OUT", "g1_generated_mealy_large") / "RESULT.json"


def expected(transitions, word):
    state = 0; outputs = []
    for symbol in word:
        state, output = transitions[state][symbol]; outputs.append(output)
    return tuple(outputs)


def main() -> None:
    source = json.loads(RESULT.read_text()); rows = []
    for target in source["targets"]:
        learned = target["learner_result"].get("model"); checked = 0; mismatch = None
        if learned:
            model = Model.from_dict(learned)
            for length in range(8):
                for word in itertools.product(target["alphabet"], repeat=length):
                    checked += 1
                    if model.run(word) != expected(target["transitions"], word):
                        mismatch = {"word": list(word)}; break
                if mismatch: break
        rows.append({"name": target["name"], "target_states": target["states"],
                     "learner_states": len(learned["transitions"]) if learned else None,
                     "queries_relayed": target["queries_relayed"], "words_checked": checked,
                     "mismatch": mismatch, "exact_through_length_7": learned is not None and mismatch is None,
                     "learner_returncode": target["learner_returncode"], "worker_returncode": target["worker_returncode"]})
    output_vocab_sizes = [len({output for transition in target["transitions"] for _, output in transition.values()}) for target in source["targets"]]
    alphabet_sizes = [len(target["alphabet"]) for target in source["targets"]]
    audit = {"schema": "kairo.g1.generated.mealy.large.audit.v1", "query_budget": source["query_budget"],
             "targets": len(rows), "rows": rows, "alphabet_sizes": alphabet_sizes, "output_vocab_sizes": output_vocab_sizes,
             "all_exact_through_length_7": len(rows) == 2 and all(r["exact_through_length_7"] for r in rows),
             "private_target_not_loaded_by_learner": source.get("private_target_not_loaded_by_learner") is True,
             "learner_isolated_mode": source.get("learner_isolated_mode") is True,
             "independent_implementation": True, "source_result_sha256": hashlib.sha256(RESULT.read_bytes()).hexdigest(),
             "source_hashes": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in ("g1_generated_mealy_large.py", "g1_generated_mealy_learner.py", "g1_generated_mealy_worker.py", "g1_generated_mealy_large_audit.py")},
             "promotion_authorized": False,
             "finding": "Fresh generated Mealy targets were checked exhaustively through length seven; bounded family evidence only."}
    audit_name = os.environ.get("G1_MEALY_LARGE_AUDIT", "AUDIT_G1_GENERATED_MEALY_LARGE.json")
    (ROOT / "verification" / audit_name).write_text(json.dumps(audit, indent=2) + "\n")
    print(json.dumps({"targets": len(rows), "all_exact_through_length_7": audit["all_exact_through_length_7"], "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__": main()
