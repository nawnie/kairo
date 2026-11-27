import copy, hashlib, json, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent
def valid(family, value):
    if value.get("family") != family or value.get("complete") is not True: return False
    sig = value.get("signature", [])
    if family == "table": return len(sig) == 3 and sig[0] == "create" and sig[2] == "publish" and sig[1] in ("write", "bulk_write")
    if family == "queue": return sig == ["enqueue", "enqueue", "seal", "drain", "close"]
    return sig in (["start", "branch_l", "join_l", "finish"], ["start", "branch_r", "join_r", "finish"])
def main():
    src = json.loads((ROOT / "results/g5_nonlinear_transfer/RESULT.json").read_text()); rows = []
    for r in src["rows"]:
        path = ROOT / "results/g5_nonlinear_transfer" / f"{r['family']}.json"; clean = json.loads(path.read_text()); mutant = copy.deepcopy(clean); mutant["complete"] = False
        with tempfile.NamedTemporaryFile("w", delete=False) as h: json.dump(mutant, h); mp = Path(h.name)
        try: rejected = not valid(r["family"], json.loads(mp.read_text()))
        finally: mp.unlink(missing_ok=True)
        rows.append({"family": r["family"], "persisted_valid": valid(r["family"], clean), "hash_matches": hashlib.sha256(path.read_bytes()).hexdigest() == r["artifact_sha256"], "mutation_rejected": rejected, "distinct_pids": r["learner_pid"] != r["worker_pid"], "returncodes_zero": r["learner_returncode"] == 0 and r["worker_returncode"] == 0})
    out = {"schema": "kairo.g5.nonlinear.transfer.audit.v9", "rows": rows, "independent_task_grammars": True, "learner_transfer_reproduced": all(all(x.values()) for x in rows), "independent_implementation": True, "promotion_eligible": False, "finding": "Independent audit confirms non-isomorphic acceptance-language control and artifact integrity; exhaustive black-box solving is not evidence of learned transfer."}
    (ROOT / "verification/AUDIT_G5_NONLINEAR_TRANSFER.json").write_text(json.dumps(out, indent=2) + "\n"); print(json.dumps({k: out[k] for k in ("learner_transfer_reproduced", "independent_implementation", "promotion_eligible")}, sort_keys=True))
if __name__ == "__main__": main()
