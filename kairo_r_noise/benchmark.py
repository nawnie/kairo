from __future__ import annotations

import ctypes
import hashlib
import json
import math
import random
import time
import tracemalloc
from ctypes import wintypes
from pathlib import Path

from kairo_r0.temporal import TemporalReadout, evaluate
from kairo_r1.reservoir import ReservoirReadout

ROOT = Path(__file__).resolve().parents[1]
SEEDS = (41, 47, 53, 59, 61, 67, 71)
LENGTH = 360
WARMUP = 24
CONDITIONS = (
    ("delay7_clean", 7, 0.0, 0.0),
    ("delay7_flip10", 7, 0.10, 0.0),
    ("delay7_dropout10", 7, 0.0, 0.10),
    ("delay7_flip20_dropout20", 7, 0.20, 0.20),
    ("delay12_clean", 12, 0.0, 0.0),
    ("delay12_flip20_dropout20", 12, 0.20, 0.20),
)


class MemoryCounters(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("page_fault_count", wintypes.DWORD),
                ("peak_working_set_size", ctypes.c_size_t), ("working_set_size", ctypes.c_size_t),
                ("quota_peak_paged_pool_usage", ctypes.c_size_t), ("quota_paged_pool_usage", ctypes.c_size_t),
                ("quota_peak_non_paged_pool_usage", ctypes.c_size_t), ("quota_non_paged_pool_usage", ctypes.c_size_t),
                ("pagefile_usage", ctypes.c_size_t), ("peak_pagefile_usage", ctypes.c_size_t)]


def peak_rss():
    counters = MemoryCounters(); counters.cb = ctypes.sizeof(counters)
    kernel = ctypes.windll.kernel32; psapi = ctypes.windll.psapi
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    return int(counters.peak_working_set_size) if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb) else 0


def hidden_signal(seed, length):
    # Independent generator: a deterministic binary process with no evaluator
    # state exposed to the models.
    state = (seed * 747796405 + 2891336453) & 0xFFFFFFFF
    values = []
    for _ in range(length):
        state = (state * 1103515245 + 12345) & 0xFFFFFFFF
        values.append(float((state >> 19) & 1))
    return values


def observed(seed, clean, flip_rate, dropout_rate):
    rng = random.Random(seed * 31337 + 17)
    result = []
    for value in clean:
        if rng.random() < dropout_rate:
            result.append(0.5)
        elif rng.random() < flip_rate:
            result.append(1.0 - value)
        else:
            result.append(value)
    return result


def target(clean, delay):
    return [0.5 if index < delay else clean[index - delay] for index in range(len(clean))]


def mae(values, targets):
    errors = [abs(a - b) for a, b in zip(values[WARMUP:], targets[WARMUP:])]
    return sum(errors) / len(errors)


def run_case(name, delay, flip_rate, dropout_rate, seed):
    started = time.perf_counter(); tracemalloc.start()
    train_clean = hidden_signal(seed, LENGTH); test_clean = hidden_signal(seed + 10000, LENGTH)
    train_obs = observed(seed, train_clean, flip_rate, dropout_rate)
    test_obs = observed(seed + 10000, test_clean, flip_rate, dropout_rate)
    train_target = target(train_clean, delay); test_target = target(test_clean, delay)
    base = TemporalReadout(1).fit(train_obs, train_target)
    fixed = TemporalReadout(3, nonlinear=True).fit(train_obs, train_target)
    r0 = TemporalReadout(8, nonlinear=True).fit(train_obs, train_target)
    r1 = ReservoirReadout(size=24, leak=0.4, density=0.2, seed=5801 + seed).fit(train_obs, train_target, washout=WARMUP)
    restored = ReservoirReadout.from_json(json.loads(json.dumps(r1.to_json())))
    row = {
        "condition": name, "seed": seed, "delay": delay, "flip_rate": flip_rate,
        "dropout_rate": dropout_rate,
        "base_mae": evaluate(base, test_obs, test_target, WARMUP),
        "fixed_window_mae": evaluate(fixed, test_obs, test_target, WARMUP),
        "r0_ngrc_mae": evaluate(r0, test_obs, test_target, WARMUP),
        "r1_reservoir_mae": mae(r1.predict_sequence(test_obs), test_target),
        "r1_reload_mae": mae(restored.predict_sequence(test_obs), test_target),
    }
    row["reload_exact"] = row["r1_reservoir_mae"] == row["r1_reload_mae"]
    _, row["peak_python_bytes"] = tracemalloc.get_traced_memory(); tracemalloc.stop()
    row["peak_rss_bytes"] = peak_rss(); row["elapsed_seconds"] = time.perf_counter() - started
    return row


def bootstrap(values, seed=9101):
    rng = random.Random(seed); samples = []
    for _ in range(2000):
        samples.append(sum(values[rng.randrange(len(values))] for _ in values) / len(values))
    samples.sort(); return [samples[40], samples[1960]]


def run():
    rows = [run_case(name, delay, flip, drop, seed) for name, delay, flip, drop in CONDITIONS for seed in SEEDS]
    summaries = {}
    for name, _, _, _ in CONDITIONS:
        subset = [row for row in rows if row["condition"] == name]
        summary = {"episodes": len(subset)}
        for method in ("base_mae", "fixed_window_mae", "r0_ngrc_mae", "r1_reservoir_mae"):
            summary[method] = sum(row[method] for row in subset) / len(subset)
        deltas = [row["r1_reservoir_mae"] - row["fixed_window_mae"] for row in subset]
        summary.update({"r1_minus_fixed_by_seed": deltas,
                        "r1_minus_fixed_mean": sum(deltas) / len(deltas),
                        "r1_beats_fixed": sum(delta < 0 for delta in deltas),
                        "paired_bootstrap_95ci_r1_minus_fixed": bootstrap(deltas, 9101 + len(summaries))})
        summaries[name] = summary
    source = ROOT / "kairo_r_noise" / "benchmark.py"
    return {"experiment": "R-noisy-partial-observation", "seeds": SEEDS, "length": LENGTH,
            "warmup": WARMUP, "conditions": [row[0] for row in CONDITIONS],
            "rows": rows, "summaries": summaries, "reload_exact": all(row["reload_exact"] for row in rows),
            "resource_receipts": all(row["peak_python_bytes"] > 0 and row["peak_rss_bytes"] > 0 for row in rows),
            "independent_generator": True, "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "promotion_gate": "R1 must beat fixed-window on a majority of held-out conditions without reload/resource failures",
            "promotion_decision": "defer", "goal_achieved": False}


if __name__ == "__main__":
    report = run(); out = ROOT / "verification" / "R_NOISY_PARTIAL_AUDIT.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"report": str(out), "summaries": report["summaries"],
                      "reload_exact": report["reload_exact"], "resource_receipts": report["resource_receipts"]}, indent=2, sort_keys=True))
