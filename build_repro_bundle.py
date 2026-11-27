"""Build a bounded source/fixture bundle for independent baseline checks.

The bundle intentionally excludes results/ and private runtime outputs until a
test-closure audit identifies which receipts are required. It includes every
local Kairo source package, test module, dataset, and verification artifact so
missing source closure is visible rather than silently reconstructed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "delivery" / os.environ.get("KAIRO_BUNDLE_NAME", "kairo_repro_source_20260912_c")
REQUIRED_PYTHON_MAJOR_MINOR = os.environ.get("KAIRO_REQUIRED_PYTHON_MAJOR_MINOR", "3.12")


def copy_file(src: Path, dst: Path, files: list[Path]) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    files.append(dst)


def main() -> None:
    actual_python_major_minor = f"{sys.version_info.major}.{sys.version_info.minor}"
    if actual_python_major_minor != REQUIRED_PYTHON_MAJOR_MINOR:
        raise RuntimeError(
            f"Bundle must be built with Python {REQUIRED_PYTHON_MAJOR_MINOR}; "
            f"refusing host runtime {actual_python_major_minor}"
        )
    if OUT.exists():
        raise FileExistsError(f"Refusing to overwrite {OUT}")
    OUT.mkdir(parents=True)
    copied: list[Path] = []
    for source in sorted(ROOT.glob("kairo_*")):
        if source.is_dir():
            for path in sorted(source.rglob("*.py")):
                if "__pycache__" not in path.parts:
                    copy_file(path, OUT / path.relative_to(ROOT), copied)
    for path in sorted(ROOT.glob("kairo_*.py")):
        copy_file(path, OUT / path.name, copied)
    for path in sorted(ROOT.glob("tests*.py")):
        copy_file(path, OUT / path.name, copied)
    for top in ("datasets", "verification"):
        source = ROOT / top
        if source.exists():
            for path in sorted(source.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts and path.name not in ("AUDIT_REPRO_BUNDLE_CURRENT.json", "AUDIT_G6.json"):
                    copy_file(path, OUT / path.relative_to(ROOT), copied)
    # R62's test is a replay over this bounded, non-private result fixture.
    # Do not include the multi-gigabyte historical results tree.
    fixture = ROOT / "results" / "r56_retry"
    for path in sorted(fixture.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            copy_file(path, OUT / path.relative_to(ROOT), copied)
    # Include the fresh R24 run that the independent receipt audits.
    r24_fixture = ROOT / "results" / "r24-20260913"
    for path in sorted(r24_fixture.rglob("*")) if r24_fixture.exists() else []:
        if path.is_file() and "__pycache__" not in path.parts:
            copy_file(path, OUT / path.relative_to(ROOT), copied)
    for name in ("g5_generated_generic/RESULT.json", "g5_generated_generic_stress/RESULT.json", "g5_generated_generic_hardened/RESULT.json", "g5_generated_generic_scaling/RESULT.json", "g5_generated_generic_fresh6/RESULT.json", "g5_generated_generic_fresh7/PUBLIC_RESULT.json", "g5_generated_generic_fresh8/RESULT.json", "g5_generated_dfa/RESULT.json", "g5_generated_dfa_multi/RESULT.json", "g5_generated_dfa_fresh3/RESULT.json", "g5_generated_dfa_scale2/RESULT.json", "g5_generated_dfa_fresh9/RESULT.json", "g5_generated_dfa_fresh10/RESULT.json", "g1_generated_mealy_large_fresh2/RESULT.json", "g1_generated_mealy_large_fresh4/RESULT.json", "g1_generated_mealy_large_scale2/RESULT.json", "g1_generated_mealy_large_fresh5/RESULT.json", "g1_generated_mealy_large_fresh6/RESULT.json", "g1_generated_mealy_large_fresh7/RESULT.json", "g1_generated_mealy_large_fresh8/RESULT.json", "g1_generated_mealy_large_fresh9/RESULT.json", "g1_generated_mealy_large_fresh10/RESULT.json", "g1_generated_mealy_large_fresh11/RESULT.json", "g1_generated_mealy_large_fresh12/RESULT.json", "g1_generated_mealy_fresh13/RESULT.json"):
        path = ROOT / "results" / name
        if path.exists():
            copy_file(path, OUT / path.relative_to(ROOT), copied)
    # Public fixture for the fresh G3 independent mechanism audit; never bundle
    # the scorer-only CAUSE_KEY.private.json.
    g3_fixture = ROOT / "results" / "g3_mechanism_independent"
    for name in ("PUBLIC_METRICS.json", "CALIBRATION_LABELS.json", "LEARNER_PUBLIC.json"):
        path = g3_fixture / name
        if path.exists():
            copy_file(path, OUT / path.relative_to(ROOT), copied)
    # Preserve the historical files explicitly referenced by AGENTS/HANDOFF.
    for name in ("GOAL.md", "R21_REPORT.md", "R21_PROTOCOL.md", "R22_REPORT.md", "R22_PROTOCOL.md", "R22_NEXT_EXPERIMENT.md", "R23_REPORT.md", "R23_PROTOCOL.md"):
        path = ROOT / name
        if path.exists():
            copy_file(path, OUT / name, copied)
    delivery_receipt = ROOT / "delivery" / "R23_DRIVE_DELIVERY_RECEIPT.json"
    if delivery_receipt.exists():
        copy_file(delivery_receipt, OUT / "delivery" / delivery_receipt.name, copied)
    for name in ("README.md", "AGENTS.md", "HANDOFF.md", "R24_PROTOCOL.md", "R24_SQLITE_REPORT.md", "KAIRO_ROADMAP_EXECUTION.md", "ROADMAP_STATUS.md", "FINAL_ROADMAP_AUDIT.md", "CLEAN_HEAD_DEPENDENCY_GAP.json", "CLEAN_HEAD_SOURCE_REVISION_PROPOSAL.md", "G5_OS_ISOLATION_PREFLIGHT.md", "G5_WINDOWS_SANDBOX_PROBE.md", "G5_ELEVATED_NEXT_STEP.md", "NEXT_DISCRIMINATING_TESTS.md", "N1_PREREGISTERED_FOLLOWUP_REPORT.md", "N1_PREREGISTERED_CLEAN_V2_PROTOCOL.md", "G5_REPORT.md", "G3_LEARNER_REPORT.md", "G3_POSITION_VARIATION_PROTOCOL.md", "G3_MECHANISM_INDEPENDENT_PROTOCOL.md", "G4_GENERATED_CONTEXT_RETENTION_PROTOCOL.md", "G4_COMPOSITIONAL_DESCRIPTOR_PROTOCOL.md", "R10_TEMPORAL_EXTENSION_PROTOCOL.md", "R23_FRONTIER_CHALLENGES_PROTOCOL.md", "G1_FRESH12_PROTOCOL.md"):
        path = ROOT / name
        if path.exists():
            copy_file(path, OUT / name, copied)
    bundled_roadmap = OUT / "FINAL_ROADMAP_AUDIT.md"
    if bundled_roadmap.exists():
        text = bundled_roadmap.read_text(encoding="utf-8")
        text = re.sub(r"(?m)^Bundle `delivery/kairo_repro_source_[^`]+`", f"Bundle `delivery/{OUT.name}`", text, count=1)
        bundled_roadmap.write_text(text, encoding="utf-8")
    for name in ("g5_generated_dfa.py", "g5_generated_dfa_learner.py", "g5_generated_dfa_worker_stdin.py", "g5_generated_dfa_audit.py", "g5_dfa_channel_audit.py", "g5_os_isolation_preflight.py", "g5_windows_sandbox_probe.ps1", "g1_generated_mealy_large.py", "g1_generated_mealy_learner.py", "g1_generated_mealy_worker.py", "g1_generated_mealy_large_audit.py", "g1_mealy_product_audit.py", "n1_fresh_epoch_sweep.py", "n1_fresh_epoch_sweep_audit.py", "n1_epoch12_fresh.py", "n1_epoch12_fresh_audit.py", "n1_epoch12_fresh_replay.py", "g3_fresh_counterfactual.py", "g3_fresh_counterfactual_learner.py", "g3_fresh_counterfactual_audit.py", "g3_position_invariant_learner.py", "g3_position_invariant_audit.py", "g3_insertion_variation.py", "g3_insertion_learner.py", "g3_insertion_audit.py", "g3_mechanism_independent.py", "g3_mechanism_independent_learner.py", "g3_mechanism_independent_audit.py", "g4_factorized_descriptor.py", "g4_factorized_descriptor_audit.py", "g4_factorized_runtime_learner.py", "g4_factorized_runtime_audit.py", "g4_unfamiliar_generated_cost.py", "g4_shared_capacity_signature_cost.py", "g4_generated_context_retention.py", "g4_compositional_descriptor.py", "g4_compositional_descriptor_audit.py", "r10_temporal_extension.py", "r23_frontier_challenges.py"):
        path = ROOT / name
        if path.exists():
            copy_file(path, OUT / name, copied)
    for name in ("g6_finalize_audit.py", "n1_independent_optimizer_replay.py", "n1_preregistered_clean_v2.py", "n1_preregistered_clean_v2_audit.py", "r24_audit.py", "g5_publicize_fresh7.py", "A2_A3_REVIEW.md", "CLEAN_HEAD_BASELINE_REPORT.md", "FULL_TEST_AUDIT.md", "AUDIT_G0.json", "n1_preregistered_tuning.py", "n1_preregistered_tuning_audit.py", "n1_tuning_execution_replay.py"):
        path = ROOT / name
        if path.exists():
            copy_file(path, OUT / name, copied)
    copy_file(ROOT / "repro_bundle_current_audit.py", OUT / "repro_bundle_current_audit.py", copied)
    manifest = {
        "schema": "kairo.repro.source_bundle.v1",
        "source_checkout": str(ROOT),
        "head": __import__("subprocess").check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "python": sys.version,
        "python_major_minor": REQUIRED_PYTHON_MAJOR_MINOR,
        "included": "all kairo_* Python source, tests*.py, datasets/, verification/, and selected governing docs",
        "excluded": ["results/ except results/r56_retry/", "delivery/", ".git/", "verification/AUDIT_G6.json (derived final audit; regenerated to a bundle-local runtime path)", "verification/AUDIT_REPRO_BUNDLE_CURRENT.json (generated by the bundle-local audit)", "private runtime outputs not under datasets/ or verification/"],
        "files": {str(p.relative_to(OUT)).replace("\\", "/"): {"bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in copied},
    }
    (OUT / "BUNDLE_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"bundle": str(OUT), "files": len(copied), "results_fixture_included": "results/r56_retry", "head": manifest["head"]}, sort_keys=True))


if __name__ == "__main__":
    main()
