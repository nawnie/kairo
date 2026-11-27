"""Replay the frozen N1 tuning selection with the independent MLP module."""
import hashlib
import json
from pathlib import Path
from n1_independent_optimizer_replay import MLP, family, pattern_encode, pattern_vocab, trace_encode, labels_for

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "verification" / "AUDIT_N1_PREREGISTERED_TUNING.json"
OUT = ROOT / "verification" / "AUDIT_N1_PREREGISTERED_TUNING_EXECUTION_REPLAY.json"
DONOR = [([], "start"), (["a"], "new"), (["a", "a"], "repeat"),
         (["a", "b"], "new"), (["a", "b", "a"], "return"),
         (["a", "b", "c"], "all_new3"), (["a", "b", "c", "a"], "revisit4"),
         (["a", "b", "c", "d"], "all_new4")]


def main():
    data = json.loads(SRC.read_text())
    cfg = data["selected_configuration"]
    labels = tuple(sorted({label for _, label in DONOR}))
    targets = [labels.index(label) for _, label in DONOR]
    alphabet = list("abcdefghijklmnop")
    vocab = pattern_vocab()
    raw_samples = [trace_encode(word, alphabet) for word, _ in DONOR]
    structured_samples = [pattern_encode(word, vocab) for word, _ in DONOR]
    source_rows = {(row["family_seed"], row["seed"]): row for row in data["rows"]}
    matches = []
    raw_sum = structured_sum = 0.0
    for family_seed in range(62001, 62021):
        heldout = family(family_seed)
        words = [word for word, _ in heldout]
        expected = [labels_for(word) for word in words]
        for seed in range(10):
            raw = MLP(len(alphabet) * 4 + 1, cfg["hidden"], len(labels), seed + 9800)
            structured = MLP(len(vocab) + 1, cfg["hidden"], len(labels), seed + 9800)
            raw.train(raw_samples, targets, cfg["epochs"], cfg["learning_rate"])
            structured.train(structured_samples, targets, cfg["epochs"], cfg["learning_rate"])
            raw_predictions = [labels[raw.predict(trace_encode(word, alphabet))] for word in words]
            structured_predictions = [labels[structured.predict(pattern_encode(word, vocab))] for word in words]
            raw_accuracy = sum(a == b for a, b in zip(raw_predictions, expected)) / len(expected)
            structured_accuracy = sum(a == b for a, b in zip(structured_predictions, expected)) / len(expected)
            raw_sum += raw_accuracy
            structured_sum += structured_accuracy
            prior = source_rows[(family_seed, seed)]
            matches.append(raw_predictions == prior["raw_predictions"] and structured_predictions == prior["structured_predictions"] and expected == prior["expected"])
    out = {"schema": "kairo.n1.preregistered.tuning.execution.replay.v1",
           "source_receipt_sha256": hashlib.sha256(SRC.read_bytes()).hexdigest(),
           "implementation": "n1_independent_optimizer_replay.MLP; no Kairo optimizer imports",
           "configuration": cfg, "rows": len(matches),
           "all_expected_and_predictions_match_source": all(matches),
           "raw_mean": raw_sum / len(matches), "structured_mean": structured_sum / len(matches),
           "reran_training": True, "promotion_authorized": False}
    OUT.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, sort_keys=True))


if __name__ == "__main__":
    main()
