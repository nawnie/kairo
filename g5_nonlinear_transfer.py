"""G5 v9: black-box search across non-isomorphic hidden acceptance languages."""
from __future__ import annotations
import hashlib, json, random, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CASES = (("table", ("create", "write", "bulk_write", "publish"), 3, 300001),
         ("queue", ("enqueue", "seal", "drain", "close"), 5, 300002),
         ("graph", ("start", "branch_l", "branch_r", "join_l", "join_r", "finish"), 4, 300003))

def main() -> None:
    outdir = ROOT / "results" / "g5_nonlinear_transfer"; outdir.mkdir(parents=True, exist_ok=True); rows = []
    with tempfile.TemporaryDirectory(prefix="kairo_g5_nonlinear_") as temp:
        base = Path(temp); public = base / "public"; private = base / "private"; public.mkdir(); private.mkdir()
        for family, actions, target_len, seed in CASES:
            labels = [f"opaque_{x}" for x in random.Random(seed).sample(range(100000), len(actions))]
            shuffled = labels[:]; random.Random(seed + 1).shuffle(shuffled); artifact = outdir / f"{family}.json"
            (public / f"{family}.json").write_text(json.dumps({"labels": shuffled, "max_length": target_len}) + "\n")
            (private / f"{family}.json").write_text(json.dumps({"family": family, "labels": dict(zip(labels, actions)), "artifact": str(artifact)}) + "\n")
            worker = subprocess.Popen([sys.executable, str(ROOT / "g5_nonlinear_worker.py"), str(private / f"{family}.json")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            learner = subprocess.Popen([sys.executable, "-I", str(ROOT / "g5_nonlinear_learner.py"), str(public / f"{family}.json")], cwd=public, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            count = 0
            while True:
                request = json.loads(learner.stdout.readline()); count += 1; worker.stdin.write(json.dumps(request) + "\n"); worker.stdin.flush(); reply = json.loads(worker.stdout.readline()); learner.stdin.write(json.dumps(reply) + "\n"); learner.stdin.flush()
                if reply["complete"]:
                    result = json.loads(learner.stdout.readline()); break
            learner.stdin.close(); worker.stdin.close(); learner.wait(30); worker.wait(30)
            rows.append({"family": family, "requests": count, "candidate": result["candidate"], "artifact": json.loads(artifact.read_text()), "artifact_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(), "learner_pid": learner.pid, "worker_pid": worker.pid, "learner_returncode": learner.returncode, "worker_returncode": worker.returncode})
    out = {"schema": "kairo.g5.nonlinear.transfer.v9", "rows": rows, "private_truth_loaded": False, "independent_task_grammars": True, "promotion_authorized": False, "finding": "A generic black-box exhaustive planner solves alternative, repetition, and branching acceptance languages; this is a bounded solver control, not learned causal transfer."}
    (outdir / "RESULT.json").write_text(json.dumps(out, indent=2) + "\n"); print(json.dumps({"families": len(rows), "all_complete": len(rows) == 3, "promotion_authorized": False}, sort_keys=True))

if __name__ == "__main__": main()
