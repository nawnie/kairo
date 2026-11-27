import ast
from collections import Counter
import json
from pathlib import Path
import random
import unittest

from kairo_r6a.programs import Experiment, ORIGIN, experiment_pool, replay
from kairo_r6b.benchmark import fixtures, run_case
from kairo_r6b.growing import GrowingResearcher
from kairo_r6b.language import compile_language
from kairo_r6b.reference import execute, language


class CompositionTests(unittest.TestCase):
    def test_exact_language_counts(self):
        self.assertEqual(Counter(c.complexity for c in compile_language()),
                         {0: 4, 1: 236, 2: 2592, 3: 8832})

    def test_compiler_exact_ast_set_matches_separate_generator(self):
        def key(value):
            return json.dumps(value, sort_keys=True)
        actual = {key(c.ast()) for c in compile_language()}
        reference = {key(a) for _, a in language()}
        self.assertEqual(actual, reference)
        self.assertEqual(len(actual), 11664)

    def test_every_circuit_on_persistent_reference_trajectory(self):
        rng = random.Random(260907)
        # Fixed coverage of resets, waits and reads, then varied continuations.
        prefix = [Experiment(2, 1, (0, 1, 1), 2), Experiment(1, 0, (1, 0), 2),
                  Experiment(1, 1, (0, 0, 1)), Experiment(0, 0, (1,), 2)]
        pool = experiment_pool()
        for circuit in compile_language():
            left = right = ORIGIN
            for exp in prefix + [rng.choice(pool) for _ in range(8)]:
                a, left = circuit.run(exp, left)
                b, right = execute(circuit.ast(), exp.to_dict(), right)
                self.assertEqual((a, left), (b, right))

    def test_all_six_growth_runs_predict_all_174_questions(self):
        public, truths = fixtures()
        for row in public:
            result = run_case(row, truths[row['dataset_id']], 'growing')
            self.assertEqual(result['supported_correct'], 174, row['dataset_id'])
            self.assertEqual(result['false_supported'], 0)
            self.assertTrue(result['reference_check']['passed'])
            self.assertEqual(result['explanation']['compiled_bound'], 3)

    def test_all_six_truths_share_public_initial_evidence(self):
        public, _ = fixtures()
        self.assertTrue(all(p['initial_evidence'] == public[0]['initial_evidence'] for p in public))

    def test_triple_composition_is_constructed_after_counterexamples(self):
        public, truths = fixtures()
        row = public[3]
        result = run_case(row, truths[row['dataset_id']], 'growing')
        self.assertEqual([e['compiled_bound'] for e in result['compile_events']], [1, 2, 3])
        self.assertEqual(result['compile_events'][0]['reason'], 'audit_apparent_agreement_against_next_language')
        self.assertEqual(result['compile_events'][-1]['reason'], 'observed_counterexample_exhausted_language')
        self.assertEqual(result['explanation']['minimum_complexity'], 3)
        self.assertIn(truths[row['dataset_id']], result['surviving_executable_asts'])

    def test_hard_two_edit_failure_is_preserved_and_growth_recovers(self):
        public, truths = fixtures()
        row = public[3]
        limited = run_case(row, truths[row['dataset_id']], 'audit', 2)
        recovered = run_case(row, truths[row['dataset_id']], 'growing', 3)
        self.assertEqual(limited['false_supported'], 122)
        self.assertEqual(recovered['false_supported'], 0)
        self.assertEqual(recovered['supported_correct'], 174)

    def test_early_answers_are_provisional(self):
        learner = GrowingResearcher(experiment_pool())
        exp = Experiment(0, 0, (0, 1))
        learner.observe(exp, ((0,), (1,)))
        answer = learner.answers([(Experiment(0, 0, (1,)),)])[0]
        self.assertEqual(answer['status'], 'provisional')
        self.assertFalse(learner.explanation()['larger_bounds_audited'])

    def test_zero_trial_budget_does_not_fake_completed_audit(self):
        public, truths = fixtures()
        result = run_case(public[0], truths[public[0]['dataset_id']], 'growing', max_trials=0)
        self.assertEqual(result['supported_correct'], 0)
        self.assertEqual(result['stop_reason'], 'trial_budget')
        self.assertTrue(all(a['status'] == 'provisional' for a in result['answers']))

    def test_growth_replays_all_historical_evidence(self):
        learner = GrowingResearcher(experiment_pool())
        learner.observe(Experiment(0, 0, (0,)), ((0,),))
        learner.observe(Experiment(0, 0, (0,)), ((1,),))
        expected = [(p, state) for p in compile_language(learner.max_complexity)
                    if (state := replay(p, learner.records)) is not None]
        self.assertEqual(learner.candidates, expected)

    def test_base_limit_exhaustion_remains_unresolved(self):
        learner = GrowingResearcher(experiment_pool(), 0)
        exp = Experiment(0, 0, (0,))
        learner.observe(exp, ((0,),))
        learner.observe(exp, ((1,),))
        self.assertEqual(learner.explanation()['status'], 'representation_limit')
        self.assertEqual(learner.answers([(exp,)])[0]['status'], 'unresolved')

    def test_growth_and_learner_cannot_load_evaluator_truth(self):
        root = Path(__file__).resolve().parents[1] / 'kairo_r6b'
        for name in ('language.py', 'researcher.py', 'growing.py'):
            tree = ast.parse((root / name).read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertNotIn('benchmark', node.module or '')
                    self.assertNotIn('reference', node.module or '')
                if isinstance(node, ast.Name):
                    self.assertNotIn(node.id, {'open', 'Path', 'truths', 'truth_ast', 'fixtures'})


if __name__ == '__main__':
    unittest.main()
