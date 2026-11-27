"""Focused structural and data-integrity checks for the RSI lineage validator.

All artifacts are synthetic temporary files. These tests exercise declared bytes and
graph shape only; they do not execute Kairo, experiments, tools, or private data.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from kairo_rsi_lineage import SCHEMA, validate


class LineageValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.index_path = self.root / "index.json"
        self.artifact_path = self.root / "evidence.md"
        self.artifact_path.write_bytes(b"synthetic public evidence\n")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def evidence_record(
        self,
        record_id: str = "evidence-1",
        *,
        artifact_path: str = "evidence.md",
        artifact_sha256: str | None = None,
        links: list[dict[str, str]] | None = None,
        cycle_id: str | None = None,
    ) -> dict[str, object]:
        if artifact_sha256 is None:
            artifact_sha256 = hashlib.sha256(self.artifact_path.read_bytes()).hexdigest()
        record: dict[str, object] = {
            "id": record_id,
            "kind": "evidence",
            "artifact_path": artifact_path,
            "artifact_sha256": artifact_sha256,
            "links": links or [],
            "attributes": {"role": "test_receipt"},
        }
        if cycle_id is not None:
            record["cycle_id"] = cycle_id
        return record

    def write_index(self, records: list[dict[str, object]]) -> dict[str, object]:
        self.index_path.write_text(
            json.dumps({"schema": SCHEMA, "records": records}, sort_keys=True),
            encoding="utf-8",
        )
        return validate(Path("index.json"), root=self.root)

    def error_codes(self, report: dict[str, object]) -> set[str]:
        issues = report["issues"]
        return {
            issue["code"]
            for issue in issues
            if issue["severity"] == "error"
        }

    def test_context_only_index_pass_is_explicitly_nonpromoting(self) -> None:
        report = self.write_index([self.evidence_record()])

        self.assertEqual(report["verdict"], "structural_pass")
        self.assertEqual(report["records_checked"], 1)
        self.assertEqual(report["research_cycle_coverage"], "context_only")
        self.assertEqual(report["error_count"], 0)
        self.assertIn(
            "no_research_cycle_records",
            {issue["code"] for issue in report["issues"]},
        )
        self.assertFalse(report["promotion_authorized"])
        self.assertFalse(report["kairo_runtime_launched"])

    def test_changed_artifact_bytes_are_rejected(self) -> None:
        record = self.evidence_record()
        self.artifact_path.write_bytes(b"changed after the declared hash\n")

        report = self.write_index([record])

        self.assertEqual(report["verdict"], "structural_fail")
        self.assertIn("artifact_hash_mismatch", self.error_codes(report))

    def test_missing_declared_artifact_is_rejected(self) -> None:
        record = self.evidence_record(artifact_path="missing.md")

        report = self.write_index([record])

        self.assertEqual(report["verdict"], "structural_fail")
        self.assertIn("missing_artifact", self.error_codes(report))

    def test_duplicate_record_ids_are_rejected(self) -> None:
        report = self.write_index(
            [self.evidence_record("same"), self.evidence_record("same")]
        )

        self.assertEqual(report["verdict"], "structural_fail")
        self.assertIn("duplicate_record_id", self.error_codes(report))

    def test_dangling_lineage_link_is_rejected(self) -> None:
        report = self.write_index(
            [
                self.evidence_record(
                    links=[{"relation": "motivated_by", "target_id": "missing"}]
                )
            ]
        )

        self.assertEqual(report["verdict"], "structural_fail")
        self.assertIn("dangling_link", self.error_codes(report))

    def test_cyclic_lineage_graph_is_rejected(self) -> None:
        second_path = self.root / "second.md"
        second_path.write_bytes(b"second synthetic receipt\n")
        first = self.evidence_record(
            "first",
            links=[{"relation": "motivated_by", "target_id": "second"}],
            cycle_id="synthetic-cycle",
        )
        second = {
            "id": "second",
            "kind": "evidence",
            "artifact_path": "second.md",
            "artifact_sha256": hashlib.sha256(second_path.read_bytes()).hexdigest(),
            "links": [{"relation": "motivated_by", "target_id": "first"}],
            "attributes": {"role": "test_receipt"},
            "cycle_id": "synthetic-cycle",
        }

        report = self.write_index([first, second])

        self.assertEqual(report["verdict"], "structural_fail")
        self.assertIn("lineage_cycle", self.error_codes(report))


if __name__ == "__main__":
    unittest.main()
