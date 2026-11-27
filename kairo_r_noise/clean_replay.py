from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_clean():
    code = (
        "import json; from kairo_r_noise.benchmark import run; "
        "r=run(); print(json.dumps({'summaries':r['summaries'],"
        "'reload_exact':r['reload_exact'],'resource_receipts':r['resource_receipts']}, sort_keys=True))"
    )
    completed = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                               capture_output=True, text=True, check=True)
    return json.loads(completed.stdout.strip())


def main():
    first = run_clean(); second = run_clean()
    source = ROOT / "kairo_r_noise" / "benchmark.py"
    config = {"seeds": [41, 47, 53, 59, 61, 67, 71], "length": 360,
              "warmup": 24, "conditions": ["delay7_clean", "delay7_flip10",
              "delay7_dropout10", "delay7_flip20_dropout20", "delay12_clean",
              "delay12_flip20_dropout20"]}
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    config_hash = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    out = ROOT / "verification" / "R_NOISY_CLEAN_PROCESS_REPLAY.json"
    out.write_text(json.dumps({
        "clean_process_count": 2,
        "replay_exact": first == second,
        "source_sha256": source_hash,
        "config_sha256": config_hash,
        "results": first,
        "scope": "synthetic noisy temporal tasks only; no program-understanding transfer claim",
    }, indent=2) + "\n")
    print(json.dumps({"report": str(out), "replay_exact": first == second,
                      "source_sha256": source_hash, "config_sha256": config_hash}, sort_keys=True))


if __name__ == "__main__": main()
