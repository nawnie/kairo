import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parent
SPEC_PATH = ROOT / "datasets" / "KAIRO_ACADEMIC_CONCEPT_EMBEDDING_EVAL_V1.json"


class AcademicConceptEmbeddingEvalContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))

    def test_eval_is_offline_and_does_not_preselect_a_winner(self) -> None:
        self.assertEqual(self.spec["execution_state"], "planned_offline")
        self.assertFalse(self.spec["qu_access_allowed"])
        self.assertFalse(self.spec["model_download_allowed"])
        self.assertEqual(
            self.spec["measurement_protocol"]["result_status_until_measured"],
            "not_evaluated",
        )

    def test_candidate_profiles_keep_facts_separate_from_hypotheses(self) -> None:
        candidates = {item["candidate_id"]: item for item in self.spec["candidates"]}
        self.assertEqual(
            set(candidates),
            {
                "all-minilm-l6-v2",
                "embeddinggemma-300m",
                "embeddinggemma-2-text",
                "embeddinggemma-2-multimodal",
            },
        )
        for candidate in candidates.values():
            self.assertIn("documented_facts", candidate)
            self.assertIn("benchmark_hypotheses", candidate)
        self.assertEqual(
            candidates["all-minilm-l6-v2"]["documented_facts"]["maximum_input_wordpieces"],
            256,
        )
        self.assertEqual(
            candidates["embeddinggemma-2-multimodal"]["documented_facts"]["parameters"],
            740000000,
        )
        self.assertEqual(
            candidates["embeddinggemma-2-text"]["benchmark_hypotheses"]["accuracy_advantage_over_minilm"],
            "unmeasured",
        )

    def test_eval_covers_quality_hardware_and_data_isolation(self) -> None:
        quality = set(self.spec["quality_metrics"])
        hardware = set(self.spec["hardware_metrics"])
        self.assertTrue({"recall_at_5", "ndcg_at_10", "source_provenance_coverage"} <= quality)
        self.assertTrue({"input_tokens_per_second", "peak_process_rss_mib", "oom_events"} <= hardware)
        self.assertEqual(
            set(self.spec["required_corpus_partitions"]),
            {"training_feedback", "validation", "test"},
        )
        self.assertGreaterEqual(len(self.spec["required_case_families"]), 8)

    def test_pi_promotion_gates_measure_the_user_proposed_tradeoff(self) -> None:
        gates = self.spec["promotion_gates"]
        self.assertEqual(gates["input_tokens_per_second_min"], 10.0)
        self.assertEqual(gates["oom_events_max"], 0)
        self.assertEqual(gates["swap_out_bytes_max"], 0)
        self.assertEqual(gates["source_provenance_coverage_min"], 1.0)
        self.assertIn("mrl_128_ndcg_at_10_drop_vs_768_max", gates)


if __name__ == "__main__":
    unittest.main()
