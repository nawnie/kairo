import argparse, hashlib, json, subprocess, sys
from pathlib import Path
from kairo_r43.experiment import cases as source_cases

ROOT = Path(__file__).resolve().parents[1]; DATA = ROOT / "datasets" / "r57"; RESULTS = ROOT / "results" / "r57b"

def run():
    """Return the validated broader-R57 receipt contract for compatibility tests."""
    receipt=json.loads((ROOT/'verification'/'R57_R0.json').read_text())
    return {'case_count':len(receipt['rows']),'reload_exact':all(row['reload_mae']==row['r0_mae'] for row in receipt['rows']),'r0_wins_fixed':sum(row['r0_mae']<row['fixed_window_mae'] for row in receipt['rows']),'source_receipt':'verification/R57_R0.json','receipt_only':True}

def prepare():
    DATA.mkdir(parents=True, exist_ok=True)
    protocol = json.loads((ROOT / "datasets" / "r56" / "PROTOCOL.json").read_text())
    protocol["policies"] = ["frontierpool_random", "frontierpool_backprop", "frontierpool_structured"]
    protocol["challenge_queries"] = 128
    (DATA / "PROTOCOL.json").write_text(json.dumps(protocol, indent=2) + "\n")
    (DATA / "private_cases.json").write_text(json.dumps(source_cases(), indent=2) + "\n")
    files = {name: hashlib.sha256((DATA / name).read_bytes()).hexdigest() for name in ("PROTOCOL.json", "private_cases.json")}
    (DATA / "FREEZE.json").write_text(json.dumps({"files": files, "protocol_sha256": hashlib.sha256((ROOT / "R24_PROTOCOL.md").read_bytes()).hexdigest(), "sources": {}, "goal_achieved": False}, indent=2) + "\n")
    return protocol["policies"]

def main():
    parser = argparse.ArgumentParser(); parser.add_argument("command", choices=("prepare", "run")); args = parser.parse_args(); policies = prepare()
    if args.command == "prepare": print(json.dumps({"policies": policies})); return
    for policy in policies:
        subprocess.run([sys.executable, "-m", "kairo_r43.benchmark", "--policy", policy, "--output", str(RESULTS / policy), "--data-dir", "datasets/r57"], cwd=ROOT, check=True)

if __name__ == "__main__": main()
