"""Public-only structural diagnosis; no private cause labels are loaded."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_counterfactual"


def diagnose(row):
    base, perturbed = row["baseline"], row["perturbed"]
    base_out, out = base["outputs"], perturbed["outputs"]
    output_integrity = "path_verified_transformed" not in out
    observation_integrity = not ("branch_taken" in out and "branch_taken" not in base_out)
    persistence_integrity = perturbed["artifact"] == base["artifact"]
    # A committed artifact is the expected postcondition; an unchanged baseline means the write was suppressed.
    if base["artifact"].get("committed") is True and perturbed["artifact"].get("committed") is False:
        persistence_integrity = False
    return {"case": row["case"], "diagnosis": {"output_integrity": output_integrity, "observation_integrity": observation_integrity, "persistence_integrity": persistence_integrity}}


def main():
    public = json.loads((RUN / "PUBLIC_OBSERVATIONS.json").read_text())
    out = {"schema": "kairo.g3.counterfactual.learner.v1", "private_key_loaded": False, "rows": [diagnose(x) for x in public]}
    (RUN / "LEARNER.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"predictions": len(out["rows"]), "private_key_loaded": False}, sort_keys=True))


if __name__ == "__main__": main()
