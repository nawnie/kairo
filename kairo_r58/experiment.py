import argparse, hashlib, json, subprocess, sys
from pathlib import Path
from kairo_r57.experiment import prepare as prepare_r57

ROOT = Path(__file__).resolve().parents[1]; DATA = ROOT / "datasets" / "r58"; RESULTS = ROOT / "results" / "r58b"

def prepare():
    source = ROOT / "datasets" / "r57"; DATA.mkdir(parents=True, exist_ok=True)
    protocol = json.loads((source / "PROTOCOL.json").read_text()); protocol["challenge_queries"] = 4672; protocol["policies"] = ["frontierpool_random", "frontierpool_backprop", "frontierpool_structured"]
    (DATA / "PROTOCOL.json").write_text(json.dumps(protocol, indent=2) + "\n"); (DATA / "private_cases.json").write_text((source / "private_cases.json").read_text()); files={name:hashlib.sha256((DATA/name).read_bytes()).hexdigest() for name in ("PROTOCOL.json","private_cases.json")}; (DATA / "FREEZE.json").write_text(json.dumps({"files":files,"protocol_sha256":hashlib.sha256((ROOT/"R24_PROTOCOL.md").read_bytes()).hexdigest(),"sources":{},"goal_achieved":False},indent=2)+"\n"); return protocol["policies"]

def main():
    parser = argparse.ArgumentParser(); parser.add_argument("command", choices=("prepare", "run")); args = parser.parse_args(); policies = prepare()
    if args.command == "prepare": print(json.dumps({"policies": policies})); return
    for policy in policies: subprocess.run([sys.executable, "-m", "kairo_r43.benchmark", "--policy", policy, "--output", str(RESULTS / policy), "--data-dir", "datasets/r58"], cwd=ROOT, check=True)

if __name__ == "__main__": main()
