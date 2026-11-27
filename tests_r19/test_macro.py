import copy
import json
from pathlib import Path
import unittest
from kairo_r11.reference import execute
from kairo_r19.extract import extract
from kairo_r19.client import run, raw, interrupted, fit, satisfies
from kairo_r19.benchmark import Host

ROOT=Path(__file__).resolve().parents[1]
def load(name): return json.loads((ROOT/'datasets/r19'/name).read_text())


class MacroTests(unittest.TestCase):
    def boot(self,policy='adaptive_macro'):
        return {'macro':load('MACRO.json'),'goal':load('GOAL.json'),'protocol':load('PROTOCOL.json'),'policy':policy}

    def world(self,name): return next(w['model'] for w in load('private_worlds.json') if w['id']==name)

    def test_donor_permutation_preserves_contents(self):
        donors=load('DONORS.json')
        self.assertEqual(extract(donors)['macro'],extract(donors[::-1])['macro'])

    def test_renamed_actions_are_inferred_not_literal(self):
        donors=load('DONORS.json'); alphabet=sorted({a for d in donors for p in d['plans'] for a in p})
        names={a:f'action_{i}' for i,a in enumerate(alphabet)}
        for d in donors:
            d['source']='opaque'
            d['plans']=[[names[a] for a in p] for p in d['plans']]
            for row in d['actions']: row['action']=names[row['action']]
        value=extract(donors)['macro']; original=load('MACRO.json')['macro']
        self.assertEqual(value['repeat'],names[original['repeat']])
        self.assertEqual(value['interruption'],names[original['interruption']])
        self.assertEqual(value['suffix'],[names[a] for a in original['suffix']])

    def test_unexecuted_successful_plan_rejected(self):
        donors=load('DONORS.json');donors[0]['actions'][-1]['action']='look'
        with self.assertRaises(AssertionError):extract(donors)

    def test_disagreeing_repair_rejected(self):
        donors=load('DONORS.json');d=donors[0];d['plans'][-1][3]='north'
        start=len(d['actions'])-len(d['plans'][-1]);d['actions'][start+3]['action']='north'
        with self.assertRaises(AssertionError):extract(donors)

    def test_preflight_does_not_count_as_execution(self):
        boot=self.boot();host=Host(self.world('consecutive_2'),boot['protocol']);result=run(boot,host.handle)
        self.assertEqual(result['status'],'success');self.assertEqual(host.steps,31)
        self.assertEqual(host.resets,1);self.assertGreater(host.symbols,host.steps)
        ops=[e['request']['op'] for e in host.events]
        self.assertTrue(all(op=='query' for op in ops[:ops.index('restart')]))

    def test_cumulative_refutes_learned_interruption(self):
        boot=self.boot();host=Host(self.world('cumulative_6'),boot['protocol']);result=run(boot,host.handle)
        self.assertEqual(result['status'],'macro_conditional_abstention')
        self.assertEqual(result['validations'][-1]['kind'],'interrupted')
        self.assertFalse(result['validations'][-1]['accepted']);self.assertEqual(host.steps,0)

    def test_sparse_profile_misses_narrow_window(self):
        boot=self.boot();target=self.world('window_7');result=run(boot,Host(target,boot['protocol']).handle)
        self.assertEqual(result['status'],'success');self.assertIsNone(result['hypothesis']['threshold'])
        self.assertNotIn('7',result['samples'])
        macro=boot['macro']['macro']
        self.assertNotEqual(list(execute(target,raw(macro,7)))[-len(macro['suffix']):],macro['suffix_outputs'])

    def test_sweep_detects_nonmonotonic_window(self):
        boot=self.boot('sweep_macro');result=run(boot,Host(self.world('window_7'),boot['protocol']).handle)
        self.assertEqual(result['hypothesis']['status'],'nonmonotonic_observed');self.assertFalse(result['samples']['7'])
        self.assertTrue(result['samples']['8']);self.assertEqual(result['status'],'success')

    def test_independent_query_budget_enforcement(self):
        protocol=load('PROTOCOL.json');protocol['macro']['query_budget']=1
        host=Host(self.world('always_open'),protocol);host.handle({'op':'query','word':[]})
        with self.assertRaises(AssertionError):host.handle({'op':'query','word':[]})

    def test_independent_symbol_budget_enforcement(self):
        protocol=load('PROTOCOL.json');protocol['macro']['symbol_budget']=1
        host=Host(self.world('always_open'),protocol)
        with self.assertRaises(AssertionError):host.handle({'op':'query','word':['look','look']})

    def test_execution_requires_reset(self):
        host=Host(self.world('always_open'),load('PROTOCOL.json'))
        with self.assertRaises(AssertionError):host.handle({'op':'step','action':'look'})

    def test_forbidden_output_invalidates_validation(self):
        goal={'require':['a','b'],'forbid':['x']}
        self.assertFalse(satisfies(goal,['a','x','b']))
        self.assertFalse(satisfies(goal,['b','a']))
        self.assertTrue(satisfies(goal,['a','noise','b']))

    def test_threshold_one_does_not_divide_by_zero(self):
        self.assertIsNone(interrupted(load('MACRO.json')['macro'],12,1))

    def test_nonmonotonic_samples_forbid_threshold_fit(self):
        self.assertEqual(fit({0:True,7:False,8:True})['status'],'nonmonotonic_observed')


if __name__=='__main__': unittest.main()
