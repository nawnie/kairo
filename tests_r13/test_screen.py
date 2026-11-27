import copy
import json
from pathlib import Path
import tempfile
import unittest
from kairo_r11.model import Model
from kairo_r11.reference import execute,equivalence
from kairo_r12.compact import CompactLearner
from kairo_r13.screen import ScreenedLearner,candidates
from kairo_r13.benchmark import learn_in_process

P={'query_budget':1000,'symbol_budget':10000,'round_budget':20,'middle_depth':2,
   'random_probes':0,'random_max_length':10,'seed':9}
SEEDS={'policy':'learned_table','access_words':[('a',)*5],'suffixes':[('a','a')]}
COLD={'policy':'cold','access_words':[],'suffixes':[]}


class ScreenTests(unittest.TestCase):
    def test_prior_words_do_not_grow_initial_table(self):
        learner=ScreenedLearner(['a'],lambda w:(),P,SEEDS)
        self.assertEqual(learner.prefixes,{()});self.assertEqual(learner.suffixes,{('a',)})
        self.assertEqual(learner.cache,{():()})

    def test_agreement_keeps_table_unchanged(self):
        learner=ScreenedLearner(['a'],lambda w:tuple('x' for _ in w),P,SEEDS)
        before=(copy.deepcopy(learner.prefixes),copy.deepcopy(learner.suffixes))
        model=Model(('a',),(((0,'x'),),))
        self.assertIsNone(learner.screen(model,[()]))
        self.assertEqual((learner.prefixes,learner.suffixes),before)
        self.assertGreater(learner.screen_queries,0)
        self.assertEqual(learner.screen_queries,learner.queries)

    def test_actual_mismatch_is_returned_without_direct_seed_insertion(self):
        learner=ScreenedLearner(['a'],lambda w:tuple('y' for _ in w),P,SEEDS)
        model=Model(('a',),(((0,'x'),),))
        word=learner.screen(model,[()])
        self.assertIsNotNone(word);self.assertEqual(learner.prefixes,{()})
        event=next(e for e in learner.events if e['type']=='screening_counterexample')
        self.assertEqual(event['observed'],learner.cache[word])
        self.assertNotEqual(event['predicted'],event['observed'])

    def test_zero_quota_never_issues_uncached_screen_queries(self):
        learner=ScreenedLearner(['a'],lambda w:self.fail('screen query issued'),P,SEEDS,0)
        self.assertIsNone(learner.screen(Model(('a',),(((0,'x'),),)),[()]))
        self.assertEqual(learner.screen_queries,0)

    def test_cached_evidence_can_refute_after_quota(self):
        learner=ScreenedLearner(['a'],lambda w:tuple('y' for _ in w),P,SEEDS,0)
        learner.ask(('a','a'))
        word=learner.screen(Model(('a',),(((0,'x'),),)),[()])
        self.assertEqual(word,('a','a'));self.assertEqual(learner.screen_queries,0)
        self.assertEqual(learner.queries,1)

    def test_repeated_screening_does_not_charge_cached_observations(self):
        learner=ScreenedLearner(['a'],lambda w:tuple('x' for _ in w),P,SEEDS)
        model=Model(('a',),(((0,'x'),),));learner.screen(model,[()])
        counts=(learner.queries,learner.symbols,learner.screen_queries)
        learner.screen(model,[()]);self.assertEqual((learner.queries,learner.symbols,learner.screen_queries),counts)

    def test_screening_quota_is_global_across_rounds(self):
        learner=ScreenedLearner(['a'],lambda w:tuple('x' for _ in w),P,SEEDS,1)
        model=Model(('a',),(((0,'x'),),))
        learner.screen(model,[()]);learner.screen(model,[(),('a',)*9])
        self.assertEqual(learner.screen_queries,1)

    def test_actual_counterexample_refines_hidden_chain(self):
        target={'initial':'0','alphabet':['a'],'transitions':{
            str(i):{'a':[str(min(i+1,4)),'y' if i==3 else 'x']} for i in range(5)}}
        result=ScreenedLearner(['a'],lambda w:execute(target,w),P,SEEDS).run()
        self.assertGreater(result['screening']['accepted_counterexamples'],0)
        self.assertTrue(equivalence(target,result['model'])['equivalent'])

    def test_empty_seeds_preserve_cold_behavior_and_cost(self):
        query=lambda w:tuple('x' for _ in w)
        base=CompactLearner(['a'],query,P,COLD).run()
        screened=ScreenedLearner(['a'],query,P,COLD).run()
        for key in ('model','queries','input_symbols','status'):self.assertEqual(base[key],screened[key])
        self.assertEqual(screened['screening']['queries'],0)

    def test_total_budget_still_applies_before_screening_allowance(self):
        result=ScreenedLearner(['a'],lambda w:tuple('x' for _ in w),{**P,'query_budget':3},SEEDS,10000).run()
        self.assertEqual(result['queries'],3)
        self.assertEqual(result['status'],'query_or_symbol_budget_exhausted')
        self.assertLessEqual(result['screening']['queries'],3)

    def test_candidates_include_new_hypothesis_access_words(self):
        words=candidates(['a'],SEEDS,[(),('a',)*10])
        self.assertIn(('a',)*12,words)
        self.assertEqual(words,sorted(set(words),key=lambda w:(len(w),w)))

    def test_child_interface_and_screening_query_ranges(self):
        target={'initial':'s','alphabet':['a'],'transitions':{'s':{'a':['s','x']}}}
        with tempfile.TemporaryDirectory() as directory:
            result,records,boundary=learn_in_process(target,P,SEEDS,Path(directory),'screened_learned',10000)
        self.assertEqual(len(boundary['learner_working_copy']),9)
        self.assertEqual(boundary['teacher_equivalence_calls'],0)
        query_sum=symbol_sum=0
        for event in result['events']:
            if event['type']!='screening_pass':continue
            slice_=records[event['query_index_before']:event['query_index_after']]
            self.assertEqual(len(slice_),event['queries'])
            self.assertEqual(sum(len(r['word']) for r in slice_),event['input_symbols'])
            query_sum+=event['queries'];symbol_sum+=event['input_symbols']
        self.assertEqual(query_sum,result['screening']['queries'])
        self.assertEqual(symbol_sum,result['screening']['input_symbols'])


if __name__=='__main__':unittest.main()
