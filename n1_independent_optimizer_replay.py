"""Independent implementation of the frozen N1 follow-up optimizer replay."""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import random
from pathlib import Path


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "verification" / "AUDIT_N1_INDEPENDENT_OPTIMIZER_REPLAY.json"
DONOR = [([], "start"), (["a"], "new"), (["a", "a"], "repeat"),
         (["a", "b"], "new"), (["a", "b", "a"], "return"),
         (["a", "b", "c"], "all_new3"), (["a", "b", "c", "a"], "revisit4"),
         (["a", "b", "c", "d"], "all_new4")]


def labels_for(word: list[str]) -> str:
    if len(word) == 1:
        return "new"
    if len(set(word)) == 1:
        return "repeat"
    if len(word) == 3 and word[0] == word[2]:
        return "return"
    if len(word) == 3 and len(set(word)) == 3:
        return "all_new3"
    if len(word) == 4 and word[0] == word[3]:
        return "revisit4"
    if len(word) == 4 and len(set(word)) == 4:
        return "all_new4"
    return "new"


def family(seed: int) -> list[tuple[list[str], str]]:
    x, y, z, w = random.Random(seed).sample(list("fghijklmnop"), 4)
    return [([x], "new"), ([x, x], "repeat"), ([x, y, x], "return"),
            ([x, y, z], "all_new3"), ([x, y, z, x], "revisit4"),
            ([x, y, z, w], "all_new4")]


class MLP:
    def __init__(self, inputs: int, hidden: int, outputs: int, seed: int):
        state = seed & 0xFFFFFFFF
        def weight() -> float:
            nonlocal state
            state = (1664525 * state + 1013904223) & 0xFFFFFFFF
            return ((state / 0xFFFFFFFF) * 2.0 - 1.0) * 0.15
        self.w1 = [[weight() for _ in range(inputs)] for _ in range(hidden)]
        self.b1 = [0.0] * hidden
        self.w2 = [[weight() for _ in range(hidden)] for _ in range(outputs)]
        self.b2 = [0.0] * outputs

    def forward(self, x: list[float]) -> tuple[list[float], list[float]]:
        h = [math.tanh(sum(w * v for w, v in zip(row, x)) + b)
             for row, b in zip(self.w1, self.b1)]
        z = [sum(w * v for w, v in zip(row, h)) + b
             for row, b in zip(self.w2, self.b2)]
        peak = max(z)
        e = [math.exp(v - peak) for v in z]
        total = sum(e)
        return h, [v / total for v in e]

    def train(self, samples: list[list[float]], targets: list[int], epochs: int, rate: float) -> None:
        for _ in range(epochs):
            for x, target in zip(samples, targets):
                h, p = self.forward(x)
                d2 = list(p)
                d2[target] -= 1.0
                d1 = [(1.0 - h[j] * h[j]) * sum(d2[k] * self.w2[k][j]
                       for k in range(len(self.w2))) for j in range(len(h))]
                for k, row in enumerate(self.w2):
                    for j in range(len(row)):
                        row[j] -= rate * d2[k] * h[j]
                    self.b2[k] -= rate * d2[k]
                for j, row in enumerate(self.w1):
                    for i in range(len(row)):
                        row[i] -= rate * d1[j] * x[i]
                    self.b1[j] -= rate * d1[j]

    def predict(self, x: list[float]) -> int:
        return max(range(len(self.b2)), key=lambda i: self.forward(x)[1][i])


def trace_encode(word: list[str], alphabet: list[str]) -> list[float]:
    history = 4
    x = [0.0] * (len(alphabet) * history + 1)
    for offset, action in enumerate(word[-history:]):
        x[offset * len(alphabet) + alphabet.index(action)] = 1.0
    x[-1] = min(len(word), history) / history
    return x


def pattern_vocab(history: int = 4) -> tuple[str, ...]:
    values = {""}
    for length in range(1, history + 1):
        for word in itertools.product(range(length), repeat=length):
            if word[0] != 0 or any(value > max(word[:index]) + 1 for index, value in enumerate(word[1:], 1)):
                continue
            values.add("".join(str(value) for value in word))
    return tuple(sorted(values, key=lambda value: (len(value), value)))


def pattern_encode(word: list[str], vocab: tuple[str, ...]) -> list[float]:
    names: dict[str, int] = {}
    pattern: list[str] = []
    for action in word[-4:]:
        if action not in names:
            names[action] = len(names)
        pattern.append(str(names[action]))
    x = [0.0] * (len(vocab) + 1)
    x[vocab.index("".join(pattern))] = 1.0
    x[-1] = min(len(word), 4) / 4
    return x


def main() -> None:
    raw_labels = tuple(sorted({label for _, label in DONOR}))
    alphabet = list("abcdefghijklmnop")
    vocab = pattern_vocab()
    rows = []
    for family_seed in range(41001, 41016):
        heldout = family(family_seed)
        for seed in range(8):
            raw = MLP(len(alphabet) * 4 + 1, 16, len(raw_labels), seed + 7600)
            structured = MLP(len(vocab) + 1, 16, len(raw_labels), seed + 7600)
            raw_samples = [trace_encode(word, alphabet) for word, _ in DONOR]
            pattern_samples = [pattern_encode(word, vocab) for word, _ in DONOR]
            targets = [raw_labels.index(label) for _, label in DONOR]
            raw.train(raw_samples, targets, 12, 0.05)
            structured.train(pattern_samples, targets, 12, 0.05)
            expected = [labels_for(word) for word, _ in heldout]
            raw_pred = [raw_labels[raw.predict(trace_encode(word, alphabet))] for word, _ in heldout]
            structured_pred = [raw_labels[structured.predict(pattern_encode(word, vocab))] for word, _ in heldout]
            rows.append({"family_seed": family_seed, "seed": seed, "expected": expected,
                         "raw_predictions": raw_pred, "structured_predictions": structured_pred,
                         "raw_accuracy": sum(a == b for a, b in zip(raw_pred, expected)) / len(expected),
                         "structured_accuracy": sum(a == b for a, b in zip(structured_pred, expected)) / len(expected)})
    out = {"schema": "kairo.n1.independent.optimizer_replay.v1", "configuration": {"history": 4, "hidden_size": 16, "epochs": 12, "learning_rate": 0.05, "optimizer_seeds": list(range(8)), "family_seeds": list(range(41001, 41016))}, "paired_runs": len(rows), "rows": rows, "raw_mean": sum(r["raw_accuracy"] for r in rows) / len(rows), "structured_mean": sum(r["structured_accuracy"] for r in rows) / len(rows), "structured_wins": sum(r["structured_accuracy"] > r["raw_accuracy"] for r in rows), "ties": sum(r["structured_accuracy"] == r["raw_accuracy"] for r in rows), "independent_implementation": True, "promotion_authorized": False, "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    OUT.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("paired_runs", "raw_mean", "structured_mean", "structured_wins", "ties", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
