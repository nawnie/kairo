import ast
import copy
import json
from pathlib import Path
import random
import unittest

from kairo_r6a.programs import Experiment,ORIGIN,experiment_pool,replay
from kairo_r7.benchmark import check_frozen,records_from
from kairo_r7.freeze import step
from kairo_r7.learn import load
from kairo_r7.programs import ordered_programs
from kairo_r7.researcher import ConstraintResearcher
from kairo_r8.search import search
from kairo_r8.researcher import PriorResearcher

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = load(ROOT/'results/r7/LEARNED_LIBRARY.json')


def independent_scan(order,records):
    checks = 0
    for program in order:
        memory,context,ok = 0,0,True
        for exp,obs in records:
            if exp.resets:
                memory = 0
            context = (context+exp.waits)%2
            for action,row in zip(exp.actions,obs):
                checks += 1
                output = (program.output//(2**(2*memory+action)))%2
                if any(value!=output for value in row):
                    ok = False
                    break
                memory = (program.update//(2**(4*memory+2*action+context)))%2
            if not ok:
                break
        if ok:
            return program,(memory,context,0,0),checks
    return None,None,checks


class R8Tests(unittest.TestCase):
    def histories(self):
        rng = random.Random(91329)
        for _ in range(18):
            truth = {'update':rng.randrange(256),'output':rng.randrange(16)}
            state,records = ORIGIN,[]
            for _ in range(rng.randint(1,15)):
                exp = rng.choice(experiment_pool())
                obs,state = step(truth,exp.to_dict(),state)
                records.append((exp,obs))
            yield records

    def test_full_work_counts_and_first_candidates_match_independent_scan(self):
        for records in self.histories():
            for mode,lib in (('general',None),('learned',LIBRARY)):
                p,s,checks = independent_scan(ordered_programs(lib)[0],records)
                result = search(records,LIBRARY,mode)
                self.assertEqual((result['candidate'],result['state'],result['action_checks']),(p,s,checks))
                self.assertFalse(result['support_claimed'])

    def test_portfolio_work_bound_and_resource_limit_on_random_histories(self):
        for records in self.histories():
            a = search(records,LIBRARY,'general')
            b = search(records,LIBRARY,'learned')
            p = search(records,LIBRARY,'portfolio')
            self.assertLessEqual(p['action_checks'],2*min(a['action_checks'],b['action_checks']))
            self.assertEqual(replay(p['candidate'],records),p['state'])
            self.assertEqual(sum(p['checks_by_stream'].values()),p['action_checks'])
            for budget in (0,1,17,p['action_checks']-1,p['action_checks']):
                limited = search(records,LIBRARY,'portfolio',budget)
                self.assertLessEqual(limited['action_checks'],budget)
                self.assertEqual(limited['candidate'] is not None,budget>=p['action_checks'])

    def test_empty_evidence_and_impossible_sensor_are_explicit(self):
        empty = search([],LIBRARY,budget=0)
        self.assertEqual(empty['status'],'provisional')
        self.assertEqual(empty['action_checks'],0)
        exp = Experiment(0,0,(0,),2)
        impossible = search([(exp,((0,1),))],LIBRARY)
        self.assertEqual(impossible['status'],'representation_limit')
        self.assertIsNone(impossible['candidate'])

    def test_invalid_budget_and_observations_rejected(self):
        for value in (-1,True,0.5):
            with self.assertRaises(ValueError):
                search([],LIBRARY,budget=value)
        with self.assertRaises(ValueError):
            search([(Experiment(0,0,(0,),1),((True,),))],LIBRARY)

    def test_all_priors_preserve_complete_candidates_and_support(self):
        questions = [(e,) for e in experiment_pool()[:8]]
        for records in list(self.histories())[:5]:
            baseline = ConstraintResearcher(experiment_pool(),records)
            for policy in ('uniform','learned','mixture'):
                learner = PriorResearcher(experiment_pool(),records,LIBRARY,policy)
                self.assertEqual(learner.candidates,baseline.candidates)
                self.assertEqual(learner.answers(questions),baseline.answers(questions))
                learner.next_experiment()
                self.assertEqual(learner.candidates,baseline.candidates)

    def test_mixture_preserves_uniform_half_mass_floor(self):
        records = next(self.histories())
        learner = PriorResearcher(experiment_pool(),records,LIBRARY,'mixture')
        masses = learner.masses()
        total = sum(masses)
        self.assertTrue(all(2*len(masses)*m>=total for m in masses))
        self.assertTrue(all(m>0 for m in masses))

    def test_experiment_score_matches_independent_fraction_calculation(self):
        from fractions import Fraction
        from kairo_r6a.programs import cost
        records = next(self.histories())
        pool = experiment_pool()[:20]
        learner = PriorResearcher(pool,records,LIBRARY,'mixture')
        masses = learner.masses()
        possibilities = []
        for exp in pool:
            observations = [p.run(exp,s)[0] for p,s in learner.candidates]
            if len(set(observations))<2:
                continue
            expectation = sum(Fraction(m,sum(masses))*observations.count(obs) for m,obs in zip(masses,observations))
            possibilities.append((expectation,cost(exp),exp.key(),exp))
        self.assertTrue(possibilities)
        if possibilities:
            expected = min(possibilities,key=lambda x:x[:3])[-1]
            self.assertEqual(learner.next_experiment(),expected)

    def test_learning_library_is_not_mutated(self):
        before = copy.deepcopy(LIBRARY)
        records = next(self.histories())
        learner = PriorResearcher(experiment_pool(),records,LIBRARY)
        learner.next_experiment()
        search(records,LIBRARY)
        self.assertEqual(LIBRARY,before)

    def test_frozen_inputs_intact(self):
        self.assertEqual(len(check_frozen(ROOT/'datasets/r8')),3)

    def test_learner_modules_do_not_import_evaluator_truth(self):
        for filename in ('search.py','researcher.py'):
            tree = ast.parse((ROOT/'kairo_r8'/filename).read_text())
            imports = [n.module or '' for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
            self.assertFalse(any(any(word in module for word in ('freeze','benchmark','reference')) for module in imports))


if __name__ == '__main__':
    unittest.main()
