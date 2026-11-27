import unittest
from kairo_interfaces.contracts import CanonicalResult, QwenAdvisory, apply_qwen_advisory, QWEN_ROLE


class QwenAdvisoryContractTests(unittest.TestCase):
    def proposal(self):
        return QwenAdvisory(("op_1", "op_2"), 0.7, "f3817196d142", "a" * 64, "b" * 64)

    def test_advice_cannot_change_canonical_answer(self):
        canonical = CanonicalResult("S answer", "verified", "independent")
        application = apply_qwen_advisory(self.proposal(), canonical)
        self.assertEqual(application.canonical_before, canonical)
        self.assertEqual(application.canonical_after, canonical)
        self.assertFalse(application.authority_changed)

    def test_missing_provenance_rejected(self):
        with self.assertRaises(ValueError):
            QwenAdvisory(("op_1",), 0.5, "", "a" * 64, "b" * 64)

    def test_non_shadow_advice_rejected(self):
        with self.assertRaises(ValueError):
            QwenAdvisory(("op_1",), 0.5, "model", "a" * 64, "b" * 64, shadow_only=False)

    def test_qwen_is_subconscious(self):
        self.assertEqual(self.proposal().role, QWEN_ROLE)
        with self.assertRaises(ValueError):
            QwenAdvisory(("op_1",), 0.5, "model", "a" * 64, "b" * 64, role="conscious")


if __name__ == "__main__":
    unittest.main()
