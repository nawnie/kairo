from __future__ import annotations

import hashlib
import json
import random
import time
from pathlib import Path

from kairo_event_stream.experiment import YieldHead

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "queue_helper"
ARMS = 4
SEEDS = tuple(range(6200, 6212))
STEPS = 36
CONDITIONS = ("valid", "missing", "corrupt", "burst_corrupt", "stale", "permuted")
POLICIES = ("random", "s", "r0", "n2_frozen_event")


def regime(seed: int, t: int) -> int:
    # A new workload generator: a Markov-like lane rotation with a seed-specific
    # burst period, deliberately different from the event and SQLite generators.
    phase = (seed % 4 + (t // (5 + seed % 3)) + ((t * t + seed) % 3)) % ARMS
    return phase


def load_for(seed: int, t: int, lane: int) -> int:
    return (seed * 7 + t * 3 + lane * 11) % 5


def load_head(state: dict) -> YieldHead:
    head = YieldHead()
    network = head.network
    network.w1 = state["w1"]
    network.b1 = state["b1"]
    network.w2 = state["w2"]
    network.b2 = state["b2"]
    return head


def run_episode(seed: int, policy: str, head: YieldHead | None = None,
                condition: str = "valid") -> dict:
    rng = random.Random(seed + 9917)
    loads = [1, 1, 1, 1]
    last_arm = 0
    last_reward = 0
    delayed: list[int] = []
    reward = 0
    trace = []
    for t in range(STEPS):
        current = regime(seed, t)
        if condition == "permuted":
            current = (1, 3, 0, 2)[current]
        delayed.append(current)
        delay = {"stale": 5}.get(condition, 2)
        hint = delayed[t - delay] if t >= delay else None
        if condition == "missing":
            hint = None
        elif condition == "corrupt" and hint is not None:
            hint = (hint + 1) % ARMS
        elif condition == "burst_corrupt" and hint is not None and 12 <= t < 23:
            hint = (hint + 1) % ARMS
        hint_integrity = not (condition == "corrupt" or
                              (condition == "burst_corrupt" and 12 <= t < 23))

        fallback = max(range(ARMS), key=lambda a: (loads[a], -a))
        if policy == "random":
            arm = rng.randrange(ARMS)
        elif policy == "s":
            arm = fallback
        elif policy == "r0":
            arm = hint if hint is not None else fallback
        elif policy == "n2_frozen_event":
            if hint is None or not hint_integrity:
                arm = fallback
            else:
                hint_score = head.score([hint, hint, last_arm, last_reward, t % 8])
                fallback_score = head.score([fallback, hint, last_arm, last_reward, t % 8])
                arm = hint if hint_score >= fallback_score else fallback
        else:
            raise ValueError(policy)

        # Queue-routing utility: the selected lane is rewarded when it serves
        # the active workload, with a small congestion penalty. This is not the
        # event-stream equality reward and produces a real artifact trace.
        congestion = load_for(seed, t, arm) + loads[arm]
        outcome = int(arm == current and congestion <= 6)
        reward += outcome
        loads[arm] = max(0, min(4, loads[arm] + (0 if outcome else 1) - (1 if arm == current else 0)))
        trace.append({"t": t, "arm": arm, "hint": hint, "hint_integrity": hint_integrity,
                      "current_hidden": current, "congestion": congestion, "outcome": outcome})
        loads = [max(0, min(4, x + ((t + lane + seed) % 3 == 0))) for lane, x in enumerate(loads)]
        last_arm, last_reward = arm, outcome
    return {"seed": seed, "policy": policy, "condition": condition,
            "reward": reward, "steps": STEPS, "trace": trace}


def frozen_state() -> tuple[dict, str]:
    receipt = json.loads((ROOT / "verification" / "EVENT_STREAM_AUDIT.json").read_text())
    state = receipt["network_state"]
    model_hash = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    return state, model_hash


def artifact_hash(row: dict) -> str:
    return hashlib.sha256(json.dumps(row["trace"], sort_keys=True).encode()).hexdigest()


def run() -> dict:
    started = time.perf_counter()
    state, model_hash = frozen_state()
    head = load_head(state)
    results = {}
    for condition in CONDITIONS:
        results[condition] = {}
        for policy in POLICIES:
            rows = [run_episode(seed, policy, head, condition) for seed in SEEDS]
            entry = {
                "episodes": len(rows),
                "steps": sum(row["steps"] for row in rows),
                "reward": sum(row["reward"] for row in rows),
                "episode_rewards": [row["reward"] for row in rows],
                "artifact_sha256": [artifact_hash(row) for row in rows],
            }
            results[condition][policy] = entry
        baseline = results[condition]["s"]["episode_rewards"]
        for policy in POLICIES:
            if policy == "s":
                continue
            deltas = [a - b for a, b in zip(results[condition][policy]["episode_rewards"], baseline)]
            results[condition][policy].update({
                "paired_delta_vs_s": deltas,
                "paired_delta_mean_vs_s": sum(deltas) / len(deltas),
                "episodes_won_vs_s": sum(delta > 0 for delta in deltas),
                "episodes_tied_vs_s": sum(delta == 0 for delta in deltas),
            })
    source = ROOT / "kairo_queue_helper" / "experiment.py"
    return {
        "experiment": "queue-routing-frozen-event-head-transfer",
        "fresh_seeds": SEEDS,
        "conditions": CONDITIONS,
        "policies": POLICIES,
        "steps_per_episode": STEPS,
        "arms": ARMS,
        "retrained": False,
        "feature_retuned": False,
        "network": "MLP(22,8,2) frozen from event-stream training",
        "frozen_model_sha256": model_hash,
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "regime_hidden_from_learner": True,
        "results": results,
        "promotion_gate": "frozen N2 must be non-inferior to S on fresh conditions; no global promotion otherwise",
        "production_weight_decision": "defer",
        "independent_execution_required": True,
        "elapsed_seconds": time.perf_counter() - started,
    }


if __name__ == "__main__":
    report = run()
    out = ROOT / "verification" / "QUEUE_HELPER_FROZEN_TRANSFER.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"report": str(out), "results": report["results"],
                      "retrained": report["retrained"],
                      "frozen_model_sha256": report["frozen_model_sha256"]},
                     indent=2, sort_keys=True))
