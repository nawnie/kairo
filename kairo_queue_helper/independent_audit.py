from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARMS = 4
SEEDS = tuple(range(6200, 6212))
STEPS = 36
CONDITIONS = ("valid", "missing", "corrupt", "burst_corrupt", "stale", "permuted")
POLICIES = ("random", "s", "r0", "n2_frozen_event")


def regime(seed, t):
    return (seed % 4 + (t // (5 + seed % 3)) + ((t * t + seed) % 3)) % ARMS


def load_for(seed, t, lane):
    return (seed * 7 + t * 3 + lane * 11) % 5


def score_head(state, arm, hint, last_arm, last_reward, t):
    vector = [0.0] * 22
    vector[arm] = 1.0
    vector[4 + (hint if hint >= 0 else 4)] = 1.0
    vector[9 + last_arm] = 1.0
    vector[13] = float(last_reward)
    vector[14 + t % 8] = 1.0
    hidden = []
    for row, bias in zip(state["w1"], state["b1"]):
        hidden.append(__import__("math").tanh(sum(x * y for x, y in zip(row, vector)) + bias))
    logits = [sum(x * y for x, y in zip(row, hidden)) + bias for row, bias in zip(state["w2"], state["b2"])]
    exps = [__import__("math").exp(x - max(logits)) for x in logits]
    probs = [x / sum(exps) for x in exps]
    return probs[1]


def execute(state, seed, policy, condition):
    rng = random.Random(seed + 9917)
    loads = [1, 1, 1, 1]
    last_arm = last_reward = reward = 0
    delayed = []
    trace = []
    for t in range(STEPS):
        current = regime(seed, t)
        if condition == "permuted": current = (1, 3, 0, 2)[current]
        delayed.append(current)
        delay = 5 if condition == "stale" else 2
        hint = delayed[t - delay] if t >= delay else None
        if condition == "missing": hint = None
        elif condition == "corrupt" and hint is not None: hint = (hint + 1) % ARMS
        elif condition == "burst_corrupt" and hint is not None and 12 <= t < 23: hint = (hint + 1) % ARMS
        integrity = not (condition == "corrupt" or (condition == "burst_corrupt" and 12 <= t < 23))
        fallback = max(range(ARMS), key=lambda a: (loads[a], -a))
        if policy == "random": arm = rng.randrange(ARMS)
        elif policy == "s": arm = fallback
        elif policy == "r0": arm = hint if hint is not None else fallback
        else:
            if hint is None or not integrity: arm = fallback
            else:
                hs = score_head(state, hint, hint, last_arm, last_reward, t % 8)
                fs = score_head(state, fallback, hint, last_arm, last_reward, t % 8)
                arm = hint if hs >= fs else fallback
        congestion = load_for(seed, t, arm) + loads[arm]
        outcome = int(arm == current and congestion <= 6)
        reward += outcome
        loads[arm] = max(0, min(4, loads[arm] + (0 if outcome else 1) - (1 if arm == current else 0)))
        trace.append({"t": t, "arm": arm, "hint": hint, "hint_integrity": integrity,
                      "current_hidden": current, "congestion": congestion, "outcome": outcome})
        loads = [max(0, min(4, x + ((t + lane + seed) % 3 == 0))) for lane, x in enumerate(loads)]
        last_arm, last_reward = arm, outcome
    return reward, hashlib.sha256(json.dumps(trace, sort_keys=True).encode()).hexdigest()


def main():
    receipt = json.loads((ROOT / "verification" / "QUEUE_HELPER_FROZEN_TRANSFER.json").read_text())
    state = json.loads((ROOT / "verification" / "EVENT_STREAM_AUDIT.json").read_text())["network_state"]
    checked = {}
    matches = True
    for condition in CONDITIONS:
        checked[condition] = {}
        for policy in POLICIES:
            rewards, hashes = [], []
            for seed in SEEDS:
                reward, digest = execute(state, seed, policy, condition)
                rewards.append(reward); hashes.append(digest)
            expected = receipt["results"][condition][policy]
            ok = sum(rewards) == expected["reward"] and hashes == expected["artifact_sha256"]
            checked[condition][policy] = {"match": ok, "reward": sum(rewards)}
            matches = matches and ok
    out = ROOT / "verification" / "QUEUE_HELPER_INDEPENDENT_EXECUTION.json"
    out.write_text(json.dumps({"independent_execution_path": True,
                               "independent_training_replication": False,
                               "matches_primary_receipt": matches,
                               "checked": checked}, indent=2) + "\n")
    print(json.dumps({"report": str(out), "matches_primary_receipt": matches,
                      "conditions": len(checked), "policies": len(POLICIES)}, sort_keys=True))


if __name__ == "__main__":
    main()
