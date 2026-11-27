"""Build a reproducible clean-HEAD baseline with explicitly declared fixtures.

The git HEAD archive is kept intact.  The two overlays are compatibility
dependencies/fixtures that the archived tracked tests import or consume; they
are recorded with hashes and are not presented as part of the historical HEAD.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tarfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "delivery" / "kairo_clean_head_baseline_20260912_e"
HEAD = "e295c894bf1db24729980066f97d6faeb4c86b8f"


def tree_hash(path: Path) -> str:
    digest = hashlib.sha256()
    for item in sorted(path.rglob("*")):
        if item.is_file():
            digest.update(str(item.relative_to(path)).replace("\\", "/").encode())
            digest.update(hashlib.sha256(item.read_bytes()).digest())
    return digest.hexdigest()


def main() -> None:
    if OUT.exists():
        raise SystemExit(f"refusing to overwrite existing baseline: {OUT}")
    OUT.mkdir(parents=True)
    archive = subprocess.run(
        ["git", "archive", "--format=tar", HEAD], cwd=ROOT,
        check=True, capture_output=True,
    ).stdout
    tar_path = OUT / ".head.tar"
    tar_path.write_bytes(archive)
    with tarfile.open(tar_path) as tar:
        tar.extractall(OUT, filter="data")
    tar_path.unlink()
    shutil.copytree(ROOT / "kairo_r11", OUT / "kairo_r11")
    shutil.copytree(ROOT / "kairo_r12", OUT / "kairo_r12")
    shutil.copytree(ROOT / "kairo_r23", OUT / "kairo_r23", dirs_exist_ok=True)
    shutil.copytree(ROOT / "results" / "r56_retry", OUT / "results" / "r56_retry")
    (OUT / "datasets" / "r43").mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "datasets" / "r43" / "private_cases.json", OUT / "datasets" / "r43" / "private_cases.json")
    manifest = {
        "schema": "kairo.clean_head.baseline.bundle.v1",
        "head": HEAD,
        "tracked_head_archive": True,
        "overlays": {
            "kairo_r11": {"role": "missing_import_dependency", "tree_sha256": tree_hash(OUT / "kairo_r11")},
            "kairo_r12": {"role": "missing_import_dependency", "tree_sha256": tree_hash(OUT / "kairo_r12")},
            "kairo_r23": {"role": "missing_import_dependency", "tree_sha256": tree_hash(OUT / "kairo_r23")},
            "results/r56_retry": {"role": "frozen_R62_offline_fixture", "tree_sha256": tree_hash(OUT / "results" / "r56_retry")},
            "datasets/r43/private_cases.json": {"role": "missing_tracked_test_fixture", "sha256": hashlib.sha256((OUT / "datasets" / "r43" / "private_cases.json").read_bytes()).hexdigest()},
        },
        "promotion_authorized": False,
        "interpretation": "Historical HEAD plus explicitly declared dependency and fixture overlays; overlay contents are not claimed to be tracked by HEAD.",
    }
    (OUT / "CLEAN_HEAD_BASELINE_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"bundle": str(OUT), "head": HEAD, "overlays": manifest["overlays"]}, sort_keys=True))


if __name__ == "__main__":
    main()
