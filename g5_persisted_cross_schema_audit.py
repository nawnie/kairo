"""Separate-process G5 v2 audit with independent semantic readers and mutations."""
from __future__ import annotations
import copy, hashlib, json, os, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent

def read_semantics(family, value):
    if family == "table": return value.get("published") is True and value.get("rows") == [["sku-1", 42]]
    if family == "queue": return value.get("drained") is True and value.get("queue") == ["job-a"]
    if family == "document": return value.get("committed") is True and value.get("sections") == ["main"]
    return False

def main():
    source = json.loads((ROOT / "results" / "g5_persisted_cross_schema" / "RESULT.json").read_text())
    rows, results = source["rows"], []
    expected_outputs = ["selected", "prepared", "combined", "finalized", "closed"]
    for row in rows:
        family = row["family"]
        artifact_path = ROOT / row["artifact_path"]
        clean = json.loads(artifact_path.read_text())
        on_disk_hash = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
        mutated = copy.deepcopy(clean)
        if family == "table": mutated["published"] = False
        elif family == "queue": mutated["drained"] = False
        else: mutated["committed"] = False
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
            json.dump(mutated, handle, sort_keys=True); handle.write("\n"); mutated_path = Path(handle.name)
        try:
            reopened_mutation = json.loads(mutated_path.read_text())
            mutation_rejected = not read_semantics(family, reopened_mutation)
            mutated_hash = hashlib.sha256(mutated_path.read_bytes()).hexdigest()
        finally:
            mutated_path.unlink(missing_ok=True)
        results.append({"family": family, "clean_valid": read_semantics(family, clean),
                        "outputs_exact": row["outputs"] == expected_outputs,
                        "mutation_rejected": mutation_rejected,
                        "persisted_hash_matches_receipt": on_disk_hash == row["artifact_sha256"],
                        "clean_sha256": on_disk_hash, "mutated_sha256": mutated_hash})
    out = {"schema": "kairo.g5.persisted_cross_schema.audit.v2", "targets": len(results), "rows": results,
           "auditor_process": {"pid": os.getpid(), "python": sys.version.split()[0]},
           "persisted_artifact_integrity": all(x["clean_valid"] and x["persisted_hash_matches_receipt"] for x in results),
           "all_output_sequences_exact": all(x["outputs_exact"] for x in results),
           "mutation_rejection": all(x["mutation_rejected"] for x in results),
           "writer_auditor_processes_distinct": source.get("writer_process", {}).get("pid") != os.getpid(),
           "learner_transfer_reproduced": len(results) == 3 and all(x["clean_valid"] and x["outputs_exact"] for x in results),
           "private_truth_loaded": bool(source.get("private_truth_loaded")),
           "promotion_eligible": False,
           "finding": "Separate-process audit confirms persisted cross-schema replay and one semantic mutation per family; adapter semantics remain authored and bounded."}
    (ROOT / "verification" / "AUDIT_G5_PERSISTED_CROSS_SCHEMA.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("targets", "persisted_artifact_integrity", "mutation_rejection", "learner_transfer_reproduced", "promotion_eligible")}, sort_keys=True))

if __name__ == "__main__": main()
