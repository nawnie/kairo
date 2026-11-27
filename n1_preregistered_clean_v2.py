"""Frozen 8-epoch N1 follow-up using the independent audit implementation."""
from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

from n1_independent_optimizer_replay import MLP, family, pattern_encode, pattern_vocab, trace_encode

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "verification" / "AUDIT_N1_PREREGISTERED_CLEAN_V2.json"
DONOR = [([], "start"), (["a"], "new"), (["a", "a"], "repeat"),
         (["a", "b"], "new"), (["a", "b", "a"], "return"),
         (["a", "b", "c"], "all_new3"), (["a", "b", "c", "a"], "revisit4"),
         (["a", "b", "c", "d"], "all_new4")]


def expected(word: list[str]) -> str:
    if len(word) == 1: return "new"
    if len(set(word)) == 1: return "repeat"
    if len(word) == 3 and word[0] == word[2]: return "return"
    if len(word) == 3 and len(set(word)) == 3: return "all_new3"
    if len(word) == 4 and word[0] == word[3]: return "revisit4"
    if len(word) == 4 and len(set(word)) == 4: return "all_new4"
    return "new"


def main() -> None:
    labels = tuple(sorted({label for _, label in DONOR}))
    alphabet = list("abcdefghijklmnop")
    vocab = pattern_vocab()
    donor_targets = [labels.index(label) for _, label in DONOR]
    rows = []
    for family_seed in range(42001, 42016):
        heldout = family(family_seed)
        for seed in range(8):
            raw = MLP(len(alphabet) * 4 + 1, 16, len(labels), seed + 8600)
            structured = MLP(len(vocab) + 1, 16, len(labels), seed + 8600)
            raw.train([trace_encode(w, alphabet) for w, _ in DONOR], donor_targets, 8, 0.05)
            structured.train([pattern_encode(w, vocab) for w, _ in DONOR], donor_targets, 8, 0.05)
            words = [w for w, _ in heldout]
            truth = [expected(w) for w in words]
            raw_pred = [labels[raw.predict(trace_encode(w, alphabet))] for w in words]
            structured_pred = [labels[structured.predict(pattern_encode(w, vocab))] for w in words]
            ra = sum(a == b for a, b in zip(raw_pred, truth)) / len(truth)
            sa = sum(a == b for a, b in zip(structured_pred, truth)) / len(truth)
            rows.append({"family_seed": family_seed, "seed": seed, "heldout_words": words,
                         "expected": truth, "raw_predictions": raw_pred,
                         "structured_predictions": structured_pred,
                         "raw_accuracy": ra, "structured_accuracy": sa})
    out = {"schema": "kairo.n1.preregistered.clean_v2.v1", "protocol": "N1_PREREGISTERED_CLEAN_V2_PROTOCOL.md", "configuration": {"history": 4, "hidden_size": 16, "epochs": 8, "learning_rate": 0.05, "optimizer_seeds": list(range(8)), "family_seeds": list(range(42001, 42016))}, "paired_runs": len(rows), "rows": rows, "raw_mean": sum(r["raw_accuracy"] for r in rows) / len(rows), "structured_mean": sum(r["structured_accuracy"] for r in rows) / len(rows), "structured_wins": sum(r["structured_accuracy"] > r["raw_accuracy"] for r in rows), "structured_losses": sum(r["structured_accuracy"] < r["raw_accuracy"] for r in rows), "ties": sum(r["structured_accuracy"] == r["raw_accuracy"] for r in rows), "independent_implementation": True, "promotion_authorized": False, "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    OUT.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("paired_runs", "raw_mean", "structured_mean", "structured_wins", "structured_losses", "ties")}, sort_keys=True))


if __name__ == "__main__": main()
