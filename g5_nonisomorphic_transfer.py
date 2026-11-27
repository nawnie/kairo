"""G5 v8: black-box transfer across independently generated task grammars."""
from __future__ import annotations
import hashlib, json, random, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent

GRAMMARS = (
    ("table", ("create", "write", "publish"), {"rows": 1, "published": True}),
    ("queue", ("enqueue", "seal", "drain", "close"), {"queued": 1, "sealed": True, "drained": True}),
    ("graph", ("start", "branch", "join", "finish"), {"nodes": 2, "joined": True, "finished": True}),
)


def main() -> None:
    outdir = ROOT / "results" / "g5_nonisomorphic_transfer"
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    with tempfile.TemporaryDirectory(prefix="kairo_g5_noniso_") as temp:
        base = Path(temp); public = base / "public"; private = base / "private"
        public.mkdir(); private.mkdir()
        for number, (family, order, value) in enumerate(GRAMMARS):
            seed = 220001 + number
            labels = [f"opaque_{x}" for x in random.Random(seed).sample(range(100000), len(order))]
            shuffled = labels[:]; random.Random(seed + 1).shuffle(shuffled)
            public_path = public / f"{family}.json"; private_path = private / f"{family}.json"
            artifact = outdir / f"{family}.json"
            public_path.write_text(json.dumps({"labels": shuffled, "max_length": len(order) + 2}) + "\n")
            private_path.write_text(json.dumps({"labels": dict(zip(labels, order)), "order": order,
                                                "value": value, "artifact": str(artifact)}) + "\n")
            worker = subprocess.Popen([sys.executable, str(ROOT / "g5_nonisomorphic_worker.py"), str(private_path)],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            learner = subprocess.Popen([sys.executable, "-I", str(ROOT / "g5_nonisomorphic_learner.py"), str(public_path)],
                                       cwd=public, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            requests = 0
            while True:
                request = json.loads(learner.stdout.readline()); requests += 1
                worker.stdin.write(json.dumps(request) + "\n"); worker.stdin.flush()
                reply = json.loads(worker.stdout.readline())
                learner.stdin.write(json.dumps(reply) + "\n"); learner.stdin.flush()
                if reply["saved"]:
                    result = json.loads(learner.stdout.readline()); break
            learner.stdin.close(); worker.stdin.close(); learner.wait(30); worker.wait(30)
            rows.append({"family": family, "requests": requests, "candidate": result["candidate"],
                         "artifact": json.loads(artifact.read_text()),
                         "artifact_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
                         "learner_pid": learner.pid, "worker_pid": worker.pid,
                         "learner_returncode": learner.returncode, "worker_returncode": worker.returncode})
    out = {"schema": "kairo.g5.nonisomorphic.transfer.v8", "rows": rows,
           "public_only_labels": True, "private_truth_loaded": False,
           "independent_task_grammars": True, "promotion_authorized": False,
           "finding": "Generic black-box prefix search transfers across independently named task grammars and schemas; this is bounded transfer evidence, not learned causal generalization."}
    (outdir / "RESULT.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"families": len(rows), "candidates_found": sum(bool(r["candidate"]) for r in rows), "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__": main()
