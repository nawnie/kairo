import hashlib, json, subprocess, sys
from pathlib import Path
from kairo_r68.experiment import cases

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "datasets" / "r79"
RESULTS = ROOT / "results" / "r79_retry"
POLICY = "frontier_backprop"


def prepare():
    DATA.mkdir(parents=True, exist_ok=True)
    protocol = json.loads((ROOT / "datasets" / "r68" / "PROTOCOL.json").read_text())
    protocol["policies"] = [POLICY]
    protocol["challenge_queries"] = 32
    protocol["total_queries"] = 30000
    protocol["total_symbols"] = 1000000
    protocol["state_cap"] = 256
    protocol["learning"].update({"query_budget": 25000, "symbol_budget": 750000,
                                  "middle_depth": 4, "max_middle_depth": 4,
                                  "initial_suffix_depth": 1,
                                  "initial_suffix_cap": 8,
                                  "selective_suffix_depth": 1})
    (DATA / "PROTOCOL.json").write_text(json.dumps(protocol, indent=2) + "\n")
    (DATA / "private_cases.json").write_text(json.dumps(cases()[:1], indent=2) + "\n")
    files = {n: hashlib.sha256((DATA / n).read_bytes()).hexdigest()
             for n in ("PROTOCOL.json", "private_cases.json")}
    (DATA / "FREEZE.json").write_text(json.dumps({"files": files,
        "protocol_sha256": hashlib.sha256((ROOT / "R24_PROTOCOL.md").read_bytes()).hexdigest(),
        "sources": {}, "goal_achieved": False}, indent=2) + "\n")


if __name__ == "__main__":
    prepare()
    RESULTS.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "-m", "kairo_r79.benchmark", "--policy", POLICY,
                    "--output", str(RESULTS / POLICY), "--data-dir", "datasets/r79"],
                   cwd=ROOT, check=True)
