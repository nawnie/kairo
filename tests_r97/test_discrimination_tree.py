import unittest
from collections import deque

from kairo_r11.model import Model
from kairo_r11.reference import equivalence
from kairo_r97 import DiscriminationTreeLearner


def membership(target, word):
    state = target["initial"]
    outputs = []
    for symbol in word:
        state, output = target["transitions"][state][symbol]
        outputs.append(output)
    return tuple(outputs)


def exact_counterexample(target, learned):
    alphabet = tuple(target["alphabet"])
    queue = deque([(target["initial"], 0, ())])
    seen = {(target["initial"], 0)}
    while queue:
        target_state, learned_state, prefix = queue.popleft()
        for index, symbol in enumerate(alphabet):
            target_next, target_output = target["transitions"][target_state][symbol]
            learned_next, learned_output = learned.transitions[learned_state][index]
            if target_output != learned_output:
                return prefix + (symbol,)
            pair = (target_next, learned_next)
            if pair not in seen:
                seen.add(pair)
                queue.append((target_next, learned_next, prefix + (symbol,)))
    return None


def run_exact(target, limits=None):
    learner = DiscriminationTreeLearner(
        target["alphabet"],
        lambda word: membership(target, word),
        lambda model: exact_counterexample(target, model),
        limits,
    )
    return learner.run()


class DiscriminationTreeLearnerTests(unittest.TestCase):
    def test_single_state_machine_closes_under_exact_oracle(self):
        target = {
            "alphabet": ("a", "b"),
            "initial": 0,
            "transitions": {
                0: {"a": (0, "x"), "b": (0, "y")},
            },
        }

        result = run_exact(target)

        self.assertEqual(result["status"], "equivalence_oracle_closed")
        learned = Model.from_dict(result["model"])
        self.assertTrue(equivalence(target, learned.to_dict())["equivalent"])
        self.assertEqual(len(learned.transitions), 1)

    def test_refines_with_a_long_discriminator_and_learns_exactly(self):
        target = {
            "alphabet": ("a",),
            "initial": 0,
            "transitions": {
                0: {"a": (1, "x")},
                1: {"a": (2, "x")},
                2: {"a": (3, "x")},
                3: {"a": (3, "y")},
            },
        }

        result = run_exact(target)

        self.assertEqual(result["status"], "equivalence_oracle_closed")
        learned = Model.from_dict(result["model"])
        self.assertTrue(equivalence(target, learned.to_dict())["equivalent"])
        self.assertTrue(any(len(suffix) > 1 for suffix in result["discriminators"]))
        self.assertEqual(len(learned.transitions), 4)

    def test_membership_budget_stops_without_claiming_closure(self):
        target = {
            "alphabet": ("a",),
            "initial": 0,
            "transitions": {0: {"a": (0, "x")}},
        }

        result = run_exact(target, {"membership_query_budget": 0})

        self.assertEqual(result["status"], "membership_budget_exhausted")
        self.assertIsNone(result["model"])
        self.assertEqual(result["metrics"]["equivalence_queries"], 0)

    def test_equivalence_oracle_must_return_a_real_counterexample(self):
        target = {
            "alphabet": ("a",),
            "initial": 0,
            "transitions": {0: {"a": (0, "x")}},
        }
        learner = DiscriminationTreeLearner(
            target["alphabet"],
            lambda word: membership(target, word),
            lambda model: ("a",),
        )

        with self.assertRaisesRegex(ValueError, "non-counterexample"):
            learner.run()


if __name__ == "__main__":
    unittest.main()
