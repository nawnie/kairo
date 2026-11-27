from __future__ import annotations

import hashlib
import json
from pathlib import Path

from kairo_r0.temporal import TemporalReadout, evaluate
from kairo_r1.reservoir import ReservoirReadout
from .benchmark import CONDITIONS, LENGTH, SEEDS, WARMUP, hidden_signal, observed, target

ROOT = Path(__file__).resolve().parents[1]
WEIGHTS = (0.0, 0.25, 0.5, 0.75, 1.0)


def blended_mae(fixed, recurrent, values, targets, weight):
    fixed_values = [fixed.predict(values[:index]) for index in range(len(values))]
    recurrent_values = recurrent.predict_sequence(values)
    errors = [abs((1.0 - weight) * fixed_values[index] + weight * recurrent_values[index] - targets[index])
              for index in range(WARMUP, len(targets))]
    return sum(errors) / len(errors)


def main():
    result = {}
    for name, delay, flip_rate, dropout_rate in CONDITIONS:
        result[name] = {}
        for weight in WEIGHTS:
            values = []
            for seed in SEEDS:
                train_clean = hidden_signal(seed, LENGTH); test_clean = hidden_signal(seed + 10000, LENGTH)
                train_obs = observed(seed, train_clean, flip_rate, dropout_rate)
                test_obs = observed(seed + 10000, test_clean, flip_rate, dropout_rate)
                train_target = target(train_clean, delay); test_target = target(test_clean, delay)
                fixed = TemporalReadout(3, nonlinear=True).fit(train_obs, train_target)
                recurrent = ReservoirReadout(size=24, leak=0.4, density=0.2, seed=5801 + seed).fit(train_obs, train_target, washout=WARMUP)
                values.append(blended_mae(fixed, recurrent, test_obs, test_target, weight))
            result[name][str(weight)] = {"mean_mae": sum(values) / len(values),
                                         "worst_mae": max(values), "mae_by_seed": values}
    source = ROOT / "kairo_r_noise" / "weight_sweep.py"
    report = {"experiment": "R1-fixed-window-additive-weight-sweep", "weights": WEIGHTS,
              "conditions": [item[0] for item in CONDITIONS], "seeds": SEEDS,
              "retrained_per_weight": False, "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
              "result": result, "decision": "no global weight; choose only per validated temporal adapter", "goal_achieved": False}
    out = ROOT / "verification" / "R1_WEIGHT_SWEEP.json"; out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"report": str(out), "result": result}, indent=2, sort_keys=True))


if __name__ == "__main__": main()
