import unittest

from kairo_r1.experiment import run


class R1ExperimentTests(unittest.TestCase):
    def test_recurrent_reservoir_benchmark_receipt(self):
        result = run()
        self.assertEqual(result["case_count"], 30)
        self.assertTrue(result["reload_exact"])
        self.assertGreater(result["reservoir_wins_fixed"], 0)


if __name__ == "__main__":
    unittest.main()
