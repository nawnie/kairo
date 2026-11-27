from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

from kairo_r0.temporal import TemporalReadout, evaluate
from kairo_r1.reservoir import ReservoirReadout
from .benchmark import LENGTH, WARMUP, hidden_signal, target

ROOT = Path(__file__).resolve().parents[1]
SEEDS = (73, 79, 83, 89, 97)
DELAYS = (16, 20, 24)
TOPOLOGIES = ((12, 0.2), (16, 0.2), (24, 0.2), (32, 0.2),
              (12, 0.4), (16, 0.4), (24, 0.4), (32, 0.4),
              (12, 0.7), (16, 0.7), (24, 0.7), (32, 0.7))


def fresh_observed(seed, clean, flip=0.2, dropout=0.2):
    rng = random.Random(seed * 104729 + 31337)
    result = []
    for value in clean:
        if rng.random() < dropout:
            result.append(0.5)
        elif rng.random() < flip:
            result.append(1.0 - value)
        else:
            result.append(value)
    return result


def mae(values, targets):
    errors = [abs(a - b) for a, b in zip(values[WARMUP:], targets[WARMUP:])]
    return sum(errors) / len(errors)


def delay_rows():
    rows = []
    for delay in DELAYS:
        for seed in SEEDS:
            train_clean = hidden_signal(seed, LENGTH); test_clean = hidden_signal(seed + 20000, LENGTH)
            train_obs = fresh_observed(seed, train_clean); test_obs = fresh_observed(seed + 20000, test_clean)
            train_target = target(train_clean, delay); test_target = target(test_clean, delay)
            fixed = TemporalReadout(3, nonlinear=True).fit(train_obs, train_target)
            model = ReservoirReadout(size=24, leak=0.4, density=0.2, seed=6200 + seed).fit(train_obs, train_target, washout=WARMUP)
            rows.append({"delay": delay, "seed": seed,
                         "fixed_mae": evaluate(fixed, test_obs, test_target, WARMUP),
                         "r1_mae": mae(model.predict_sequence(test_obs), test_target),
                         "reload_exact": mae(ReservoirReadout.from_json(json.loads(json.dumps(model.to_json()))).predict_sequence(test_obs), test_target) == mae(model.predict_sequence(test_obs), test_target)})
    return rows


def topology_rows():
    rows = []
    for size, leak in TOPOLOGIES:
        values = []
        for seed in SEEDS:
            train_clean = hidden_signal(seed, LENGTH); test_clean = hidden_signal(seed + 30000, LENGTH)
            train_obs = fresh_observed(seed + 40000, train_clean); test_obs = fresh_observed(seed + 70000, test_clean)
            train_target = target(train_clean, 20); test_target = target(test_clean, 20)
            model = ReservoirReadout(size=size, leak=leak, density=0.2, seed=7000 + seed).fit(train_obs, train_target, washout=WARMUP)
            values.append(mae(model.predict_sequence(test_obs), test_target))
        rows.append({"size": size, "leak": leak, "seed_count": len(SEEDS),
                     "mean_mae": sum(values) / len(values), "worst_mae": max(values), "best_mae": min(values), "mae_by_seed": values})
    return rows


def main():
    delays = delay_rows(); topology = topology_rows()
    summary = {}
    for delay in DELAYS:
        subset = [row for row in delays if row["delay"] == delay]
        deltas = [row["r1_mae"] - row["fixed_mae"] for row in subset]
        summary[str(delay)] = {"r1_mean_mae": sum(row["r1_mae"] for row in subset) / len(subset),
                               "fixed_mean_mae": sum(row["fixed_mae"] for row in subset) / len(subset),
                               "r1_minus_fixed_mean": sum(deltas) / len(deltas),
                               "r1_beats_fixed": sum(delta < 0 for delta in deltas),
                               "worst_delta": max(deltas), "reload_exact": all(row["reload_exact"] for row in subset)}
    source = ROOT / "kairo_r_noise" / "sensitivity.py"
    report = {"experiment": "R-unseen-delay-topology-sensitivity", "seeds": SEEDS,
              "delays": DELAYS, "fresh_noise_generator": True, "delay_rows": delays,
              "delay_summary": summary, "topology_rows": topology,
              "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
              "promotion_decision": "defer", "goal_achieved": False}
    out = ROOT / "verification" / "R_SENSITIVITY_AUDIT.json"; out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"report": str(out), "delay_summary": summary, "topology_rows": topology}, indent=2, sort_keys=True))


if __name__ == "__main__": main()
