import ast
import random
import unittest
from collections import Counter
from pathlib import Path

from kairo_r6a.benchmark import fixtures, negative_controls, run_case
from kairo_r6a.programs import Experiment, ORIGIN, Program, experiment_pool, grammar, replay
from kairo_r6a.reference import step, enumerate_specs
from kairo_r6a.researcher import Researcher, distinguishing_sequence


class RepairTests(unittest.TestCase):
    def test_complete_grammar_sizes_match_separate_enumerator(self):
        counts = Counter(p.family for p in grammar())
        self.assertEqual(counts, {'base': 4, 'history': 192, 'context': 16, 'sensor': 32, 'reset': 384})
        self.assertEqual(counts, Counter(p['family'] for p in enumerate_specs()))

    def test_runtime_crosscheck_all_programs_and_experiments(self):
        rng = random.Random(20260907)
        pool = experiment_pool()
        for p in grammar():
            # Origin checks plus persistent-state trajectories exercise phases.
            for exp in pool:
                self.assertEqual(p.run(exp), step(p.to_dict(), exp.to_dict()))
            left = right = ORIGIN
            for _ in range(25):
                exp = rng.choice(pool)
                lo, left = p.run(exp, left)
                ro, right = step(p.to_dict(), exp.to_dict(), right)
                self.assertEqual((lo, left), (ro, right))

    def test_same_public_evidence_has_all_four_repairs(self):
        public, _ = fixtures()
        self.assertTrue(all(p['initial_evidence'] == public[0]['initial_evidence'] for p in public[:4]))
        learner = Researcher(experiment_pool())
        for row in public[0]['initial_evidence']:
            learner.observe(Experiment.from_dict(row['experiment']), row['observation'])
        self.assertTrue(learner.expanded)
        self.assertEqual(set(learner.family_counts()), {'history', 'context', 'sensor', 'reset'})
        self.assertEqual(learner.explanation()['status'], 'ambiguous')

    def test_no_repair_before_base_failure(self):
        learner = Researcher(experiment_pool())
        learner.observe(Experiment(0, 0, (0, 1)), ((0,), (1,)))
        self.assertFalse(learner.expanded)
        self.assertEqual(learner.family_counts(), {'base': 1})

    def test_all_eight_cases_and_reference_checks(self):
        public, private = fixtures()
        for row in public:
            result = run_case(row, private[row['dataset_id']], ('history', 'context', 'sensor', 'reset'))
            self.assertEqual(result['supported_correct'], 6, row['dataset_id'])
            self.assertEqual(result['false_supported'], 0)
            self.assertTrue(result['reference_check']['passed'])
            self.assertEqual(result['explanation']['families'], [private[row['dataset_id']]['family']])

    def test_exact_equivalence_retains_causal_ambiguity(self):
        controls = negative_controls()
        case = controls['restricted_interventions']
        self.assertEqual(case['stop_reason'], 'equivalent_under_permitted_interventions')
        self.assertEqual(case['explanation']['status'], 'ambiguous')
        self.assertIn('history', case['explanation']['families'])
        self.assertIn('sensor', case['explanation']['families'])
        self.assertEqual(case['supported_correct'], 2)
        self.assertEqual(case['false_supported'], 0)

    def test_outside_language_never_claims_support(self):
        case = negative_controls()['outside_grammar']
        self.assertEqual(case['explanation']['status'], 'representation_limit')
        self.assertEqual(case['explanation']['candidate_count'], 0)
        self.assertEqual(case['unresolved'], 6)
        self.assertEqual(case['false_supported'], 0)

    def test_future_setup_witness_with_no_immediate_information(self):
        exp = Experiment(0, 0, (0,))
        a = Program('history', (0, 0, 1, 1), (1, 1, 1, 1))
        b = Program('base', (0, 0))
        witness = distinguishing_sequence((a, ORIGIN), (b, ORIGIN), (exp,))
        self.assertEqual(witness, (exp, exp))
        learner = Researcher((exp,))
        learner.candidates = [(a, ORIGIN), (b, ORIGIN)]
        self.assertEqual(learner.next_experiment(), exp)
        self.assertEqual(learner.last_selection['reason'], 'future_distinguishing_setup')
        self.assertEqual(learner.last_selection['outcome_groups'], 1)

    def test_equivalence_depends_on_interventions(self):
        history = Program('history', (0, 1, 1, 0), (1, 1, 0, 0))
        sensor = Program('sensor', (0, 1), mask=(0, 1))
        restricted = (Experiment(0, 0, (0,)), Experiment(0, 0, (1,)))
        pair = ((history, ORIGIN), (sensor, ORIGIN))
        self.assertIsNone(distinguishing_sequence(*pair, restricted))
        self.assertIsNotNone(distinguishing_sequence(*pair, experiment_pool()))

    def test_invalid_observation_does_not_mutate_evidence(self):
        learner = Researcher(experiment_pool())
        for obs in [(), ((2,),), ((0, 1),), ((True,),)]:
            with self.assertRaises(ValueError):
                learner.observe(Experiment(0, 0, (0,)), obs)
        self.assertEqual(learner.records, [])

    def test_synthesis_replays_all_evidence(self):
        public, _ = fixtures()
        learner = Researcher(experiment_pool())
        for row in public[0]['initial_evidence']:
            learner.observe(Experiment.from_dict(row['experiment']), row['observation'])
        expected = [(p, s) for p in grammar(include_base=False)
                    if (s := replay(p, learner.records)) is not None]
        self.assertEqual(learner.candidates, expected)

    def test_learner_has_no_truth_or_dataset_dependency(self):
        root = Path(__file__).resolve().parents[1] / 'kairo_r6a'
        for name in ('programs.py', 'researcher.py'):
            tree = ast.parse((root / name).read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertNotIn('benchmark', node.module or '')
                    self.assertNotIn('reference', node.module or '')
                if isinstance(node, ast.Name):
                    self.assertNotIn(node.id, {'open', 'Path', 'private_truth', 'truth', 'fixtures'})


if __name__ == '__main__':
    unittest.main()
