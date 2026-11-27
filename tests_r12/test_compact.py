import unittest
from itertools import combinations
from kairo_r11.model import Model
from kairo_r11.reference import execute,equivalence
from kairo_r12.compact import compact_suffixes,residual,CompactLearner
from kairo_r12.transfer import select_seeds
from test_transfer import P,library


class CompactTests(unittest.TestCase):
    def test_selected_suffixes_cover_all_learned_state_pairs(self):
        model=Model(('a','b'),(((1,'x'),(0,'0')),((2,'x'),(1,'1')),((0,'y'),(2,'1'))))
        suffixes={('a',),('b',),('a','a'),('a','b')}
        selected=compact_suffixes(model,suffixes)
        self.assertIn((),selected)
        for a,b in combinations(range(3),2):
            self.assertTrue(any(residual(model,a,w)!=residual(model,b,w) for w in selected))
        self.assertEqual(selected,compact_suffixes(model,set(reversed(sorted(suffixes)))))

    def test_nonseparating_suffixes_rejected(self):
        model=Model(('a',),(((0,'x'),),((1,'x'),)))
        with self.assertRaises(ValueError):compact_suffixes(model,{('a',)})

    def test_single_state_uses_empty_suffix_and_still_queries_actions(self):
        calls=[]
        def query(w):calls.append(w);return tuple('x' for _ in w)
        learner=CompactLearner(['a'],query,P,select_seeds(library(),['a'],'cold',0))
        result=learner.run()
        events=[e for e in result['events'] if e['type']=='compact_challenge_suffixes']
        self.assertEqual(events[0]['selected'],[()])
        self.assertIn(('a',),calls)

    def test_budget_stop_is_not_equivalence(self):
        learner=CompactLearner(['a'],lambda w:tuple('x' for _ in w),{**P,'query_budget':1},
            select_seeds(library(),['a'],'cold',0))
        self.assertEqual(learner.run()['status'],'query_or_symbol_budget_exhausted')

    def test_reduced_schedule_can_miss_hidden_states(self):
        target={'initial':'0','alphabet':['a'],'transitions':{
            str(i):{'a':[str(min(i+1,8)),'y' if i==7 else 'x']} for i in range(9)}}
        result=CompactLearner(['a'],lambda w:execute(target,w),{**P,'random_probes':0},
            select_seeds(library(),['a'],'cold',0)).run()
        self.assertEqual(result['status'],'provisional_no_counterexample_in_bounded_probes')
        self.assertFalse(equivalence(target,result['model'])['equivalent'])


if __name__=='__main__':unittest.main()
