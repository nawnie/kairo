from collections import Counter
import ast
import json
from pathlib import Path
import random
import unittest

from Kairo_Discovery_Lab_R5_Endogenous_Explanations.kairo_r5.models import Hypothesis,Runtime
from kairo_r6a.programs import Experiment,ORIGIN,experiment_pool
from kairo_r7.benchmark import check_frozen,records_from
from kairo_r7.learn import load
from kairo_r9.benchmark import run_case
from kairo_r9.freeze import step
from kairo_r9.programs import audit,language
from kairo_r9.reference import audit as reference_audit,language as reference_language
from kairo_r9.researcher import UnionResearcher

ROOT=Path(__file__).resolve().parents[1]
LIB=load(ROOT/'results/r7/LEARNED_LIBRARY.json')
DATA=ROOT/'datasets/r9'


class UnionTests(unittest.TestCase):
    def test_complete_union_equals_independent_raw_enumeration(self):
        self.assertEqual([p.key for p in language()],[key for key,_ in reference_language()])
        self.assertEqual(Counter(p.family for p in language()),{'mealy':11500,'composed':11664,'boolean':4096})

    def test_every_adapter_matches_independent_execution_across_history(self):
        rng=random.Random(95591)
        pool=experiment_pool()
        for program,(key,spec) in zip(language(),reference_language()):
            self.assertEqual(program.key,key)
            state=reference_state=ORIGIN
            for _ in range(4):
                exp=rng.choice(pool)
                actual,state=program.run(exp,state)
                expected,reference_state=step(spec,exp.to_dict(),reference_state)
                self.assertEqual((actual,state),(expected,reference_state))

    def test_all_mealy_adapters_preserve_archived_r5_runtime(self):
        pool=(Experiment(1,0,(0,1,0),2),Experiment(0,1,(1,1,0),1),Experiment(2,1,(0,),2))
        for p in language():
            if p.family!='mealy': continue
            original=Hypothesis('test','hidden_state',p.model.outputs,p.model.transitions)
            state,rt=ORIGIN,Runtime()
            for exp in pool:
                actual,state=p.run(exp,state)
                expected,rt=original.run(exp,rt)
                self.assertEqual(actual,expected)
                self.assertEqual(state[0],rt.local_state)

    def test_frozen_initial_survivors_match_independent_reference(self):
        for row in json.loads((DATA/'public.json').read_text()):
            records=records_from(row)
            actual,_=audit(records)
            expected,_=reference_audit(records)
            self.assertEqual([(p.key,s) for p,s in actual],[(k,s) for k,_,s in expected])

    def test_incremental_observation_equals_complete_replay(self):
        rng=random.Random(98223)
        for p in rng.sample(list(language()),5):
            learner=UnionResearcher(experiment_pool(),[],LIB)
            state=ORIGIN
            for _ in range(5):
                exp=rng.choice(experiment_pool())
                obs,state=p.run(exp,state)
                learner.observe(exp,obs)
                expected,_=audit(learner.records)
                self.assertEqual(learner.candidates,expected)

    def test_family_prior_assigns_equal_total_mass_without_pruning(self):
        learner=UnionResearcher(experiment_pool(),[],LIB)
        before=learner.candidates[:]
        sums=Counter()
        for (p,_),mass in zip(learner.candidates,learner.masses()):
            self.assertGreater(mass,0)
            sums[p.family]+=mass
        self.assertEqual(len(set(sums.values())),1)
        self.assertEqual(learner.candidates,before)

    def test_invalid_observation_is_atomic_and_boolean_controls_rejected(self):
        learner=UnionResearcher(experiment_pool(),[],LIB)
        before=learner.candidates[:]
        with self.assertRaises(ValueError): learner.observe(Experiment(0,0,(0,),1),((True,),))
        with self.assertRaises(ValueError): learner.observe(Experiment(True,0,(0,),1),((0,),))
        self.assertEqual(learner.records,[])
        self.assertEqual(learner.candidates,before)

    def scenario(self,index,families):
        row=json.loads((DATA/'public.json').read_text())[index]
        truth=json.loads((DATA/'private_truth.json').read_text())[row['dataset_id']]
        protocol=json.loads((DATA/'PROTOCOL.json').read_text())
        records=records_from(row)
        state=ORIGIN
        for exp,obs in records:
            actual,state=step(truth,exp.to_dict(),state)
            self.assertEqual(actual,obs)
        return run_case(records,truth,state,LIB,families,protocol)

    def test_union_prevents_narrow_family_false_support(self):
        narrow=self.scenario(8,('mealy',))
        union=self.scenario(8,('mealy','composed','boolean'))
        self.assertGreater(narrow['false_supported'],0)
        self.assertEqual(union['false_supported'],0)
        self.assertEqual(union['supported_correct'],union['questions_total'])
        self.assertEqual(union['explanation']['family_counts'],{'mealy':0,'composed':0,'boolean':1})

    def test_delayed_outside_world_exposes_conditional_support_limit(self):
        result=self.scenario(15,('mealy','composed','boolean'))
        self.assertGreater(result['false_supported'],0)
        self.assertGreater(sum(bool(v) for v in result['explanation']['family_counts'].values()),1)
        self.assertIn('conditional',result['explanation']['scope'])
        self.assertFalse(result['explanation']['new_representation_families_invented'])

    def test_frozen_inputs_and_no_truth_import_in_learner(self):
        self.assertEqual(len(check_frozen(DATA)),3)
        for file in ('programs.py','researcher.py'):
            tree=ast.parse((ROOT/'kairo_r9'/file).read_text())
            imports=[n.module or '' for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
            self.assertFalse(any(any(word in item for word in ('freeze','reference','benchmark')) for item in imports))


if __name__=='__main__':
    unittest.main()
