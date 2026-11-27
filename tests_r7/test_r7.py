import ast
import copy
import hashlib
from itertools import combinations
import json
from pathlib import Path
import random
import tempfile
import unittest

from kairo_r6a.programs import Experiment, ORIGIN, experiment_pool
from kairo_r6a.researcher import Researcher, distinguishing_sequence
from kairo_r7.benchmark import check_frozen, records_from, run_case
from kairo_r7.boolean import catalog, evaluate, signature, transfer_costs
from kairo_r7.constraints import solve
from kairo_r7.freeze import step
from kairo_r7.learn import canonical, learn, load
from kairo_r7.programs import all_programs, audit, ordered_programs, propose
from kairo_r7.reference import audit as exhaustive_audit
from kairo_r7.researcher import ConstraintResearcher

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'datasets/r7'


class LearningTests(unittest.TestCase):
    def test_boolean_catalog_closes_every_function_with_correct_expressions(self):
        self.assertEqual(len(catalog()), 256)
        for expected, (_, expression) in catalog().items():
            self.assertEqual(signature(expression), expected)

    def test_all_program_runtimes_match_evaluator(self):
        rng = random.Random(177)
        pool = experiment_pool()
        for program in all_programs():
            left = right = ORIGIN
            for _ in range(8):
                exp = rng.choice(pool)
                a, left = program.run(exp, left)
                b, right = step({'update': program.update, 'output': program.output}, exp.to_dict(), right)
                self.assertEqual((a, left), (b, right))

    def test_constraint_solver_exact_on_empty_and_partial_episodes(self):
        rng = random.Random(771)
        examples = [[]]
        for _ in range(20):
            spec = {'update': rng.randrange(256), 'output': rng.randrange(16)}
            state, records = ORIGIN, []
            for _ in range(rng.randint(1, 12)):
                exp = rng.choice(experiment_pool())
                observed, state = step(spec, exp.to_dict(), state)
                records.append((exp, observed))
            examples.append(records)
        for records in examples:
            actual, _ = solve(records)
            expected, _ = exhaustive_audit(records)
            self.assertEqual(actual, expected)

    def test_frozen_inputs_unchanged(self):
        hashes = check_frozen(DATA)
        self.assertEqual(len(hashes), 4)

    def test_training_derives_rule_without_truth_inputs(self):
        raw = (DATA / 'training_public.json').read_bytes()
        library = learn(json.loads(raw), hashlib.sha256(raw).hexdigest())
        self.assertEqual(len(library['macros']), 1)
        self.assertEqual(library['macros'][0]['arity'], 3)
        self.assertEqual(len(library['macros'][0]['source_episodes']), 4)
        self.assertTrue(all(r['distinct_update_functions'] == 1 for r in library['training_episodes']))
        template = library['macros'][0]['template']
        self.assertEqual(evaluate(template, {0: 1, 1: 1, 2: 0}), 1)
        self.assertEqual(evaluate(template, {0: 0, 1: 1, 2: 1}), 1)

    def test_duplicate_episode_ids_do_not_manufacture_reuse(self):
        rows = json.loads((DATA / 'training_public.json').read_text())
        duplicated = [copy.deepcopy(rows[0]) for _ in range(8)]
        self.assertEqual(learn(duplicated, 'test')['macros'], [])

    def test_ambiguous_experience_does_not_promote_a_rule(self):
        rows = [{'dataset_id': f'partial_{i}', 'initial_evidence': []} for i in range(4)]
        self.assertEqual(learn(rows, 'test')['macros'], [])

    def test_persistent_library_roundtrip_and_tamper_detection(self):
        raw = (DATA / 'training_public.json').read_bytes()
        library = learn(json.loads(raw), hashlib.sha256(raw).hexdigest())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'library.json'
            path.write_bytes(canonical(library))
            restored = load(path)
            self.assertEqual(transfer_costs(restored), transfer_costs(library))
            restored['macros'][0]['arity'] = 2
            path.write_bytes(canonical(restored))
            with self.assertRaises(ValueError): load(path)

    def test_unknown_expression_is_rejected_even_with_valid_digest(self):
        library = load(ROOT / 'results/r7/LEARNED_LIBRARY.json')
        del library['content_sha256']
        library['macros'][0]['template'] = ['python_exec', 'not allowed']
        library['content_sha256'] = hashlib.sha256(canonical(library)).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'library.json'
            path.write_bytes(canonical(library))
            with self.assertRaises(ValueError): load(path)

    def test_library_reorders_same_semantic_space_and_budget_is_honored(self):
        library = load(ROOT / 'results/r7/LEARNED_LIBRARY.json')
        base, _ = ordered_programs()
        learned, _ = ordered_programs(library)
        self.assertEqual(set(base), set(learned))
        self.assertEqual(len(base), 4096)
        self.assertNotEqual(base, learned)
        row = json.loads((DATA / 'transfer_public.json').read_text())[3]
        records = records_from(row)
        result = propose(records, library, 128)
        self.assertEqual(result['status'], 'provisional')
        self.assertLessEqual(result['programs_tested'], 128)
        self.assertEqual(propose(records, library, 0)['status'], 'search_budget_exhausted')

    def test_negative_transfer_is_retained(self):
        library = load(ROOT / 'results/r7/LEARNED_LIBRARY.json')
        row = next(r for r in json.loads((DATA / 'transfer_public.json').read_text()) if r['dataset_id'] == 'control_01')
        records = records_from(row)
        self.assertGreater(propose(records, library, 4096)['programs_tested'], propose(records, None, 4096)['programs_tested'])

    def test_outside_memory_bound_and_noisy_reads_remain_unresolved(self):
        exp = Experiment(0, 0, (0,))
        records = [(exp, ((i % 3 == 2 and 1 or 0,),)) for i in range(12)]
        learner = ConstraintResearcher((exp,), records)
        self.assertEqual(len(learner.candidates), 0)
        self.assertEqual(learner.answers([(exp,)])[0]['status'], 'unresolved')
        noisy = [(Experiment(0, 0, (0,), 2), ((0, 1),))]
        self.assertEqual(solve(noisy)[0], [])

    def test_invalid_data_does_not_mutate_state(self):
        learner = ConstraintResearcher((Experiment(0, 0, (0,)),))
        before = list(learner.candidates)
        with self.assertRaises(ValueError): learner.observe(Experiment(0, 0, (0,)), ((True,),))
        self.assertEqual(learner.records, [])
        self.assertEqual(learner.candidates, before)

    def test_anchor_equivalence_matches_old_pairwise_witness(self):
        rng = random.Random(118)
        pool = (Experiment(0, 0, (0,)), Experiment(0, 1, (1,)))
        programs = all_programs()
        for _ in range(25):
            candidates = [(p, ORIGIN) for p in rng.sample(programs, 5)]
            def first(pairs):
                for left, right in pairs:
                    result = distinguishing_sequence(left, right, pool)
                    if result is not None: return result
                return None
            self.assertEqual(first(combinations(candidates, 2)), first((candidates[0], r) for r in candidates[1:]))

    def test_learner_modules_cannot_import_frozen_truth_or_evaluator(self):
        for name in ('boolean.py', 'constraints.py', 'programs.py', 'learn.py', 'researcher.py'):
            tree = ast.parse((ROOT / 'kairo_r7' / name).read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertNotIn('freeze', node.module or '')
                    self.assertNotIn('reference', node.module or '')
                    self.assertNotIn('benchmark', node.module or '')
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    self.assertNotIn('private_truth.json', node.value)
                    self.assertNotIn('transfer_public.json', node.value)


if __name__ == '__main__':
    unittest.main()
