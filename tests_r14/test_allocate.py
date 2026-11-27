import copy
from pathlib import Path
import tempfile
import unittest
from kairo_r11.model import Model
from kairo_r11.reference import equivalence,execute
from kairo_r14.allocate import AllocatingLearner,choose,SOURCES
from kairo_r14.benchmark import learn_in_process

P={'query_budget':1000,'symbol_budget':10000,'round_budget':20,'middle_depth':2,
   'random_probes':10,'random_max_length':8,'seed':31}
C={'batch_queries':2,'batch_candidates':5,'donor_query_budget':10,'exploration_period':4,'symbol_prior':1024}
SEEDS={'policy':'learned_table','access_words':[('a',)*5],'suffixes':[('a','a')]}


def stats():return {s:{'queries':0,'symbols':0,'hits':0,'batches':0,'comparisons':0} for s in SOURCES}


class AllocationTests(unittest.TestCase):
    def test_fixed_cycles_and_skips_exhausted_sources(self):
        values=stats();cursor=0;chosen=[]
        for n in range(5):
            source,reason,cursor=choose('fixed',values,['donor','random'],n,cursor,C)
            chosen.append(source);self.assertEqual(reason,'cyclic')
        self.assertEqual(chosen,['donor','random','donor','random','donor'])

    def test_adaptive_initializes_available_sources(self):
        values=stats();values['donor']['batches']=1
        self.assertEqual(choose('adaptive',values,list(SOURCES),1,0,C)[:2],('systematic','initial'))

    def test_reward_is_divided_by_observed_symbol_cost(self):
        values=stats()
        for s in SOURCES:values[s]['batches']=2
        values['donor'].update(hits=2,symbols=100)
        values['systematic'].update(hits=3,symbols=100000)
        values['random'].update(hits=0,symbols=100)
        self.assertEqual(choose('adaptive',values,list(SOURCES),4,0,C)[0],'donor')

    def test_periodic_exploration_overrides_high_yield(self):
        values=stats()
        for s in SOURCES:values[s]['batches']=2
        values['donor'].update(hits=100,batches=40);values['random']['batches']=1
        self.assertEqual(choose('adaptive',values,list(SOURCES),3,0,C)[:2],('random','explore_least_batches'))

    def test_rational_ties_are_stable(self):
        values=stats()
        for s in SOURCES:values[s].update(batches=1,hits=2**60,symbols=2**60)
        self.assertEqual(choose('adaptive',values,list(reversed(SOURCES)),4,0,C)[0],'donor')

    def test_invalid_policy_and_limits_rejected(self):
        with self.assertRaises(ValueError):choose('invented',stats(),list(SOURCES),0,0,C)
        with self.assertRaises(ValueError):choose('fixed',stats(),[],0,0,C)
        with self.assertRaises(ValueError):AllocatingLearner(['a'],lambda w:(),P,SEEDS,'fixed',{**C,'batch_queries':0})

    def test_random_pool_is_independent_of_source_consumption_order(self):
        model=Model(('a','b'),(((0,'x'),(0,'x')),))
        first=AllocatingLearner(['a','b'],lambda w:(),P,SEEDS,'fixed',C)
        second=AllocatingLearner(['a','b'],lambda w:(),P,SEEDS,'adaptive',C)
        a=first.streams(model,[()],2);b=second.streams(model,[()],2)
        list(a['donor']);list(a['systematic'])
        self.assertEqual(list(a['random']),list(b['random']))

    def test_zero_donor_quota_keeps_systematic_queries_available(self):
        learner=AllocatingLearner(['a'],lambda w:tuple('x' for _ in w),P,SEEDS,'adaptive',{**C,'donor_query_budget':0})
        result=learner.run();self.assertEqual(result['allocation']['source_stats']['donor']['queries'],0)
        self.assertGreater(result['allocation']['source_stats']['systematic']['comparisons'],0)

    def test_counterexample_credit_requires_actual_mismatch(self):
        learner=AllocatingLearner(['a'],lambda w:tuple('y' for _ in w),P,SEEDS,'fixed',C)
        model=Model(('a',),(((0,'x'),),));before=copy.deepcopy(learner.stats)
        word,_=learner.batch('donor',iter([('a',)]),model,set(),'cyclic',['donor'],before)
        self.assertEqual(word,('a',));self.assertEqual(learner.stats['donor']['hits'],1)
        event=next(e for e in learner.events if e['type']=='allocation_counterexample')
        self.assertEqual(event['observed'],('y',));self.assertEqual(event['predicted'],('x',))

    def test_duplicates_do_not_receive_new_comparison_credit(self):
        learner=AllocatingLearner(['a'],lambda w:tuple('x' for _ in w),P,SEEDS,'fixed',C)
        model=Model(('a',),(((0,'x'),),));tested=set()
        learner.batch('donor',iter([('a',)]),model,tested,'cyclic',['donor'],copy.deepcopy(learner.stats))
        before=learner.queries
        learner.batch('systematic',iter([('a',)]),model,tested,'cyclic',['systematic'],copy.deepcopy(learner.stats))
        self.assertEqual(learner.queries,before);self.assertEqual(learner.stats['systematic']['comparisons'],0)

    def test_batch_has_both_physical_and_candidate_limits(self):
        learner=AllocatingLearner(['a'],lambda w:tuple('x' for _ in w),P,SEEDS,'fixed',C)
        model=Model(('a',),(((0,'x'),),));tested=set()
        learner.batch('random',iter([('a',)*i for i in range(1,50)]),model,tested,'cyclic',['random'],copy.deepcopy(learner.stats))
        self.assertEqual(learner.events[-1]['queries'],2)
        learner.batch('random',iter([('a',)]*100),model,tested,'cyclic',['random'],copy.deepcopy(learner.stats))
        self.assertEqual(learner.events[-1]['examined'],5)

    def test_hidden_chain_is_acquired_from_queries(self):
        target={'initial':'0','alphabet':['a'],'transitions':{
            str(i):{'a':[str(min(i+1,4)),'y' if i==3 else 'x']} for i in range(5)}}
        result=AllocatingLearner(['a'],lambda w:execute(target,w),P,SEEDS,'adaptive',C).run()
        self.assertTrue(equivalence(target,result['model'])['equivalent'])
        self.assertGreater(sum(s['hits'] for s in result['allocation']['source_stats'].values()),0)

    def test_global_budget_includes_table_and_all_sources(self):
        result=AllocatingLearner(['a'],lambda w:tuple('x' for _ in w),{**P,'query_budget':3},SEEDS,'adaptive',C).run()
        self.assertEqual(result['queries'],3);self.assertEqual(result['status'],'query_or_symbol_budget_exhausted')
        allocation=result['allocation']
        self.assertEqual(allocation['table_queries']+sum(v['queries'] for v in allocation['source_stats'].values()),3)

    def test_child_boundary_and_parent_meter_reconcile(self):
        target={'initial':'s','alphabet':['a'],'transitions':{'s':{'a':['s','x']}}}
        with tempfile.TemporaryDirectory() as directory:
            result,records,boundary=learn_in_process(target,P,SEEDS,Path(directory),'adaptive',C)
        self.assertEqual(len(boundary['learner_working_copy']),11)
        self.assertEqual(boundary['teacher_equivalence_calls'],0)
        allocation=result['allocation']
        self.assertEqual(allocation['table_symbols']+sum(v['symbols'] for v in allocation['source_stats'].values()),
                         sum(len(r['word']) for r in records))


if __name__=='__main__':unittest.main()
