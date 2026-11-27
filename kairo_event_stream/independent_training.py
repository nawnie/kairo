"""Independent training replication for the small event-stream helper.

This file intentionally does not import the primary MLP, YieldHead, or episode
runner. It reimplements row generation, feature encoding, forward propagation,
and backpropagation so the training claim is checked on a separate code path.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARMS = 4
TRAIN = tuple(range(1200, 1212))
TEST = tuple(range(2200, 2212))
STEPS = 40


def hidden_regime(seed, t):
    return (seed // 100 + t // 8 + seed % 3) % ARMS


def generate_rows():
    rows = []
    for seed in TRAIN:
        rng = random.Random(seed + 991)
        rates = [0.5] * ARMS
        previous_arm = 0
        previous_reward = 0
        delayed = []
        trace = []
        for t in range(STEPS):
            current = hidden_regime(seed, t)
            delayed.append(current)
            hint = delayed[t - 2] if t >= 2 else None
            arm = rng.randrange(ARMS)
            outcome = int(arm == current)
            trace.append((arm, -1 if hint is None else hint,
                          previous_arm, previous_reward, t, outcome))
            rates[arm] = 0.9 * rates[arm] + 0.1 * outcome
            previous_arm, previous_reward = arm, outcome
        rows.extend(trace)
    random.Random(7602).shuffle(rows)
    return rows


def encode(row):
    arm, hint, last_arm, reward, phase, _ = row
    vector = [0.0] * 22
    vector[arm] = 1.0
    vector[4 + (hint if hint >= 0 else 4)] = 1.0
    vector[9 + last_arm] = 1.0
    vector[13] = float(reward)
    vector[14 + phase % 8] = 1.0
    return vector


class IndependentHead:
    def __init__(self, seed=7601):
        state = seed & 0xFFFFFFFF

        def next_weight():
            nonlocal state
            state = (1664525 * state + 1013904223) & 0xFFFFFFFF
            return ((state / 0xFFFFFFFF) * 2.0 - 1.0) * 0.15

        self.w1 = [[next_weight() for _ in range(22)] for _ in range(8)]
        self.b1 = [0.0] * 8
        self.w2 = [[next_weight() for _ in range(8)] for _ in range(2)]
        self.b2 = [0.0] * 2

    def forward(self, values):
        h = [math.tanh(sum(w * x for w, x in zip(row, values)) + b)
             for row, b in zip(self.w1, self.b1)]
        logits = [sum(w * x for w, x in zip(row, h)) + b
                  for row, b in zip(self.w2, self.b2)]
        scale = max(logits)
        exps = [math.exp(x - scale) for x in logits]
        total = sum(exps)
        return h, [x / total for x in exps]

    def fit(self, rows, epochs=200, learning_rate=0.02):
        losses = []
        for _ in range(epochs):
            loss = 0.0
            for row in rows:
                values = encode(row)
                label = row[-1]
                hidden, probabilities = self.forward(values)
                loss -= math.log(max(probabilities[label], 1e-12))
                d2 = list(probabilities)
                d2[label] -= 1.0
                d1 = []
                for j, activation in enumerate(hidden):
                    downstream = sum(d2[k] * self.w2[k][j] for k in range(2))
                    d1.append((1.0 - activation * activation) * downstream)
                for k in range(2):
                    for j in range(8):
                        self.w2[k][j] -= learning_rate * d2[k] * hidden[j]
                    self.b2[k] -= learning_rate * d2[k]
                for j in range(8):
                    for i in range(22):
                        self.w1[j][i] -= learning_rate * d1[j] * values[i]
                    self.b1[j] -= learning_rate * d1[j]
            losses.append(loss / len(rows))
        return losses

    def score(self, arm, hint, last_arm, reward, phase):
        return self.forward(encode((arm, hint, last_arm, reward, phase, 0)))[1][1]


def run(seed, head, condition):
    rng = random.Random(seed + 991)
    rates = [0.5] * ARMS
    last_arm = last_reward = reward = 0
    delayed = []
    for t in range(STEPS):
        current = hidden_regime(seed, t)
        if condition == "permuted":
            current = (2, 0, 3, 1)[current]
        delayed.append(current)
        delay = {"stale": 4, "delay1": 1, "delay3": 3, "delay5": 5}.get(condition, 2)
        hint = delayed[t - delay] if t >= delay else None
        if condition == "missing":
            hint = None
        elif condition == "corrupt" and hint is not None:
            hint = (hint + 1) % ARMS
        elif condition == "burst_corrupt" and hint is not None and 12 <= t < 20:
            hint = (hint + 1) % ARMS
        integrity = not (condition == "corrupt" or
                         (condition == "burst_corrupt" and 12 <= t < 20))
        fallback = max(range(ARMS), key=lambda a: (rates[a], -a))
        if hint is None or not integrity:
            arm = fallback
        else:
            hs = head.score(hint, hint, last_arm, last_reward, t)
            fs = head.score(fallback, hint, last_arm, last_reward, t)
            arm = hint if hs >= fs else fallback
        outcome = int(arm == current)
        reward += outcome
        rates[arm] = 0.9 * rates[arm] + 0.1 * outcome
        last_arm, last_reward = arm, outcome
    return reward


def main():
    rows = generate_rows()
    head = IndependentHead()
    losses = head.fit(rows)
    conditions = ("valid", "missing", "permuted")
    results = {}
    for condition in conditions:
        results[condition] = {"n2_independent": sum(run(seed, head, condition) for seed in TEST)}
    state = {"w1": head.w1, "b1": head.b1, "w2": head.w2, "b2": head.b2}
    model_hash = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    primary = json.loads((ROOT / "verification" / "EVENT_STREAM_AUDIT.json").read_text())
    primary_hash = hashlib.sha256(json.dumps(primary["network_state"], sort_keys=True).encode()).hexdigest()
    row_hash = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    out = ROOT / "verification" / "EVENT_STREAM_INDEPENDENT_TRAINING.json"
    out.write_text(json.dumps({
        "independent_training_replication": True,
        "primary_implementation_imported": False,
        "train_episodes": len(TRAIN),
        "training_rows": len(rows),
        "training_rows_sha256": row_hash,
        "network": "MLP(22,8,2)",
        "epochs": 200,
        "learning_rate": 0.02,
        "initial_loss": losses[0],
        "final_loss": losses[-1],
        "independent_model_sha256": model_hash,
        "primary_model_sha256": primary_hash,
        "weights_match_primary": model_hash == primary_hash,
        "loss_curve_matches_primary": losses[0] == primary["initial_loss"] and losses[-1] == primary["final_loss"],
        "test_episodes": len(TEST),
        "conditions": conditions,
        "results": results,
        "labels": "observed outcome after independently generated random action",
        "promotion_decision": "retain guarded shadow-only scope pending cross-domain and provenance gates",
    }, indent=2) + "\n")
    print(json.dumps({"report": str(out), "training_rows": len(rows),
                      "initial_loss": losses[0], "final_loss": losses[-1],
                      "results": results, "independent_training_replication": True},
                     sort_keys=True))


if __name__ == "__main__":
    main()
