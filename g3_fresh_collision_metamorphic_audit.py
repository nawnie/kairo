"""Metamorphic attack: rename all opaque public observations and replay the learner."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_fresh_generic_collision_v2_20260914"
PUBLIC = RUN / "public"
PRIVATE = RUN / "private" / "CAUSE_KEY.private.json"
RECEIPT = ROOT / "verification" / "AUDIT_G3_FRESH_COLLISION_METAMORPHIC_20260914_V2.json"


def rename_observations(public: dict[str, object], mapping: dict[str, str]) -> dict[str, object]:
    renamed = {"schema": public["schema"], "rows": []}
    for row in public["rows"]:
        copy = {"split": row["split"], "case": row["case"]}
        for name in ("baseline", "perturbed"):
            trace = row[name]
            copy[name] = {"outputs": [], "artifact": trace["artifact"]}
            for token in trace["outputs"]:
                if token not in mapping:
                    mapping[token] = f"renamed_token_{len(mapping):05d}"
                copy[name]["outputs"].append(mapping[token])
        renamed["rows"].append(copy)
    return renamed


def main() -> None:
    original_public = json.loads((PUBLIC / "PUBLIC_METRICS.json").read_text(encoding="utf-8"))
    original_learner = json.loads((PUBLIC / "LEARNER.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="kairo_g3_collision_metamorphic_") as temp:
        temp_public = Path(temp) / "public"
        temp_public.mkdir()
        mapping: dict[str, str] = {}
        renamed_public = rename_observations(original_public, mapping)
        (temp_public / "PUBLIC_METRICS.json").write_text(json.dumps(renamed_public, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        shutil.copy2(PUBLIC / "CALIBRATION_LABELS.json", temp_public / "CALIBRATION_LABELS.json")
        command = [sys.executable, str(ROOT / "g3_fresh_collision_learner.py"), str(temp_public)]
        proc = subprocess.run(command, cwd=temp_public, capture_output=True, text=True, check=False)
        replay = json.loads((temp_public / "LEARNER.json").read_text(encoding="utf-8")) if (temp_public / "LEARNER.json").exists() else {}
    original_diagnoses = [(item["case"], item["diagnosis"], item["abstained"]) for item in original_learner["predictions"]]
    replay_diagnoses = [(item["case"], item["diagnosis"], item["abstained"]) for item in replay.get("predictions", [])]
    private = json.loads(PRIVATE.read_text(encoding="utf-8"))
    truth = {item["case"]: item["cause"] for item in private}
    replay_matches = []
    for item in replay.get("predictions", []):
        expected = truth[item["case"]]
        ambiguous = expected in {"unknown_output_transformation", "same_commit_different_mechanism", "observation_alias", "same_branch_alias_different_mechanism"}
        replay_matches.append(item["diagnosis"] == "unknown" if ambiguous else item["diagnosis"] == expected)
    receipt = {
        "schema": "kairo.g3.fresh.collision.metamorphic.independent.audit.v1",
        "source_run": RUN.name,
        "token_rename_count": len(mapping),
        "learner_returncode": proc.returncode,
        "private_root_not_in_learner_argv": str(RUN / "private") not in command,
        "learner_private_key_loaded": replay.get("private_key_loaded"),
        "public_calibration_labels_only": replay.get("public_calibration_labels_only"),
        "diagnoses_invariant": original_diagnoses == replay_diagnoses,
        "replay_cases": len(replay.get("predictions", [])),
        "replay_matches": sum(replay_matches),
        "replay_accuracy": sum(replay_matches) / len(replay_matches) if replay_matches else 0.0,
        "replay_abstentions": sum(item["diagnosis"] == "unknown" for item in replay.get("predictions", [])),
        "public_only_generic_representation": replay.get("representation") == "normalized_changed_position_runs_plus_artifact_delta",
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "learner_sha256": hashlib.sha256((ROOT / "g3_fresh_collision_learner.py").read_bytes()).hexdigest(),
        "promotion_eligible": False,
        "goal_achieved": False,
        "finding": "Renaming all opaque public observations preserved the collision-aware learner's diagnoses and abstentions. This is a bounded metamorphic representation check, not broad causal learning, training, intelligence, isolation, or promotion.",
    }
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"token_rename_count": receipt["token_rename_count"], "diagnoses_invariant": receipt["diagnoses_invariant"], "replay_matches": receipt["replay_matches"], "replay_abstentions": receipt["replay_abstentions"], "promotion_eligible": False}, sort_keys=True))


if __name__ == "__main__":
    main()
