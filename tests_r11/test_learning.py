import copy
import json
from pathlib import Path
import random
import tempfile
import unittest

from kairo_r11.sources import parse_dot
from kairo_r11.learn import Learner, BudgetExceeded
from kairo_r11.model import Model
from kairo_r11.reference import execute, equivalence
from kairo_r11.benchmark import learn_in_process

ROOT=Path(__file__).resolve().parents[1]
PROTOCOL={'query_budget':10000,'symbol_budget':200000,'round_budget':20,
          'middle_depth':2,'random_probes':150,'random_max_length':25,'seed':91}


class LearningTests(unittest.TestCase):
    def parse(self,body,moore=False):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'model.dot';path.write_text(body)
            return parse_dot(path,moore)

    def test_mealy_and_moore_observation_semantics(self):
        prefix='digraph test {\ns0 [label="off"];\ns1 [label="on"];\n__start0 -> s0 [label=""];\n'
        mealy=self.parse(prefix+'s0 -> s1 [label="a / yes"];\ns1 -> s0 [label="a / no"];\n}')
        moore=self.parse(prefix+'s0 -> s1 [label="a"];\ns1 -> s0 [label="a"];\n}',True)
        self.assertEqual(execute(mealy,('a','a')),('yes','no'))
        self.assertEqual(execute(moore,('a','a')),('on','off'))
        self.assertEqual(execute(moore,()),())

    def test_rejects_unsupported_or_nondeterministic_dot(self):
        prefix='digraph x {\ns0 [label="x"];\n__start0 -> s0 [label=""];\n'
        for tail in ('exec("bad");','s0 -> s0 [label="a / x"];\ns0 -> s0 [label="a / y"];',
                     's1 [label="y"];\ns0 -> s0 [label="a / x"];'):
            with self.subTest(tail=tail),self.assertRaises(ValueError): self.parse(prefix+tail+'\n}')

    def test_pinned_models_match_frozen_interpretation(self):
        cases=json.loads((ROOT/'datasets/r11/private_models.json').read_text())
        for case in cases:
            self.assertEqual(case['model'],parse_dot(ROOT/'sources/r11/aalpy'/case['source_path'],
                             case['source_path'].endswith('car_alarm.dot')))

    def test_serialization_preserves_repeated_reset_execution(self):
        model=Model(('a',),(((1,'off'),),((0,'on'),)))
        loaded=Model.from_dict(json.loads(json.dumps(model.to_dict())))
        self.assertEqual(loaded.run('aaa'),('off','on','off'))
        self.assertEqual(loaded.run('a'),('off',))
        for mutation in ({'schema':'bad'},{'transitions':[[[True,'x']]]},{'alphabet':['a','a']}):
            value=model.to_dict();value.update(mutation)
            with self.assertRaises(ValueError): Model.from_dict(value)

    def test_prefix_cache_counts_only_physical_queries(self):
        calls=[]
        learner=Learner(('a',),lambda w: calls.append(w) or tuple('x' for _ in w),PROTOCOL)
        self.assertEqual(learner.ask(('a','a')),('x','x'))
        self.assertEqual(learner.ask(('a',)),('x',))
        self.assertEqual((learner.queries,learner.symbols,len(calls)),(1,2,1))

    def test_observed_reset_inconsistency_is_rejected(self):
        learner=Learner(('a',),lambda w: ('x',) if len(w)==1 else ('y','x'),PROTOCOL)
        learner.ask(('a',))
        with self.assertRaisesRegex(ValueError,'non-determinism'): learner.ask(('a','a'))

    def test_zero_budget_never_returns_a_supported_model(self):
        learner=Learner(('a',),lambda w: self.fail('queried beyond budget'),{**PROTOCOL,'query_budget':0})
        result=learner.run()
        self.assertIsNone(result['model'])
        self.assertEqual(result['status'],'query_or_symbol_budget_exhausted')

    def test_symbol_budget_checked_before_query(self):
        learner=Learner(('a',),lambda w: self.fail('queried beyond budget'),{**PROTOCOL,'symbol_budget':1})
        with self.assertRaises(BudgetExceeded): learner.ask(('a','a'))

    def test_generated_machines_learn_from_word_responses(self):
        rng=random.Random(903)
        for trial in range(12):
            target={'initial':'0','alphabet':['a','b'],'transitions':{
                str(s):{a:[str(rng.randrange(4)),str(rng.randrange(3))] for a in ('a','b')} for s in range(4)}}
            result=Learner(target['alphabet'],lambda w: execute(target,w),PROTOCOL).run()
            with self.subTest(trial=trial): self.assertTrue(equivalence(target,result['model'])['equivalent'])

    def test_finite_probes_can_miss_a_long_dependency(self):
        target={'initial':'0','alphabet':['a'],'transitions':{
            str(i):{'a':[str(min(i+1,7)),'surprise' if i==6 else 'same']} for i in range(8)}}
        result=Learner(('a',),lambda w:execute(target,w),{**PROTOCOL,'random_probes':0}).run()
        self.assertEqual(result['status'],'provisional_no_counterexample_in_bounded_probes')
        self.assertFalse(equivalence(target,result['model'])['equivalent'])

    def test_child_boundary_and_independent_cost_accounting(self):
        target={'initial':'s','alphabet':['a'],'transitions':{'s':{'a':['s','x']}}}
        with tempfile.TemporaryDirectory() as directory:
            result,records,boundary=learn_in_process(target,PROTOCOL,Path(directory))
        self.assertEqual(boundary['bootstrap_fields'],['alphabet','protocol'])
        self.assertEqual(boundary['teacher_equivalence_calls'],0)
        self.assertEqual(len(boundary['learner_working_copy']),4)
        self.assertEqual(result['queries'],len(records))
        self.assertEqual(result['input_symbols'],sum(len(r['word']) for r in records))
        self.assertTrue(equivalence(target,result['model'])['equivalent'])

    def test_depth_escalation_remains_provisional(self):
        result=Learner(('a',),lambda w:tuple('x' for _ in w),{**PROTOCOL,'max_middle_depth':3}).run()
        self.assertIn({'type':'conformance_depth_growth','from':2,'to':3},result['events'])
        self.assertEqual(result['status'],'provisional_no_counterexample_in_bounded_probes')


if __name__=='__main__': unittest.main()
