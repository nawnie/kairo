import unittest
from kairo_r11.learn import BudgetExceeded
from kairo_r11.model import Model
from kairo_r11.reference import execute
from kairo_r14.delayed import DelayedCostLearner
from test_allocate import P,C,SEEDS


class DelayedTests(unittest.TestCase):
    def test_initial_table_has_no_triggering_source(self):
        learner=DelayedCostLearner(['a'],lambda w:tuple('x' for _ in w),P,SEEDS,C)
        learner.stabilize()
        self.assertEqual(sum(v['rebuild_queries'] for v in learner.stats.values()),0)
        self.assertGreater(learner.queries,0)

    def test_real_mismatch_attributes_rebuild_without_double_count(self):
        target={'initial':'0','alphabet':['a'],'transitions':{
            str(i):{'a':[str(min(i+1,4)),'y' if i==3 else 'x']} for i in range(5)}}
        result=DelayedCostLearner(['a'],lambda w:execute(target,w),P,SEEDS,C).run()
        allocation=result['allocation'];cost=sum(v['rebuild_queries'] for v in allocation['source_stats'].values())
        self.assertGreater(cost,0);self.assertLessEqual(cost,allocation['table_queries'])
        self.assertEqual(allocation['table_queries']+sum(v['queries'] for v in allocation['source_stats'].values()),result['queries'])

    def test_interrupted_rebuild_still_charged(self):
        learner=DelayedCostLearner(['a'],lambda w:tuple('x' for _ in w),{**P,'query_budget':1},SEEDS,C)
        learner.pending_source='donor'
        with self.assertRaises(BudgetExceeded):learner.stabilize()
        self.assertEqual(learner.stats['donor']['rebuild_queries'],1)
        self.assertIsNone(learner.pending_source)

    def test_downstream_cost_can_change_source_preference(self):
        learner=DelayedCostLearner(['a'],lambda w:tuple('x' for _ in w),P,SEEDS,C)
        for value in learner.stats.values():value['batches']=1
        learner.stats['donor'].update(hits=2,rebuild_symbols=100000)
        learner.stats['systematic']['hits']=1
        learner.streams=lambda model,access,depth:{s:iter([()]) for s in ('donor','systematic','random')}
        learner.counterexample(Model(('a',),(((0,'x'),),)),[()])
        first=next(e for e in learner.events if e['type']=='allocation_batch')
        self.assertEqual(first['source'],'systematic')
        self.assertEqual(first['score_stats']['donor']['symbols'],100000)


if __name__=='__main__':unittest.main()
