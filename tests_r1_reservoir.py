import unittest

from kairo_r1.reservoir import ReservoirReadout


class R1ReservoirTests(unittest.TestCase):
    def test_equation_and_reload(self):
        sequence = [float(index % 2) for index in range(80)]
        targets = [0.5 if index < 3 else sequence[index - 3] for index in range(80)]
        model = ReservoirReadout(size=8, seed=58).fit(sequence, targets, washout=8)
        restored = ReservoirReadout.from_json(model.to_json())
        self.assertEqual(model.predict_sequence(sequence), restored.predict_sequence(sequence))

    def test_seeded_topology_is_repeatable(self):
        first = ReservoirReadout(size=8, seed=58).to_json()
        second = ReservoirReadout(size=8, seed=58).to_json()
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
