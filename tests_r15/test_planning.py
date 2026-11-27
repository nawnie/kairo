import io
import unittest
from kairo_r11.model import Model
from kairo_r15.planner import advance, plan
from kairo_r15.benchmark import Host, oracle
from kairo_r15.environment import expand


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.model=Model(('a','b'),(((1,'first'),(0,'noise')),((1,'noise'),(0,'last'))))
        self.goal={'require':['first','last'],'forbid':[]}

    def test_shortest_plan(self): self.assertEqual(plan(self.model,self.goal,40),['a','b'])
    def test_budget(self): self.assertIsNone(plan(self.model,self.goal,1))
    def test_forbidden(self): self.assertIsNone(plan(self.model,{**self.goal,'forbid':['first']},40))
    def test_order_matters(self): self.assertEqual(advance(self.goal,0,'last'),(0,False))
    def test_noise_allowed(self): self.assertEqual(advance(self.goal,1,'noise'),(1,False))
    def test_one_output_not_two_events(self): self.assertEqual(advance({'require':['x','x'],'forbid':[]},0,'x'),(1,False))
    def test_forbidden_precedence(self): self.assertEqual(advance({'require':['x'],'forbid':['x']},0,'x'),(0,True))
    def test_empty_goal(self): self.assertEqual(plan(self.model,{'require':[],'forbid':[]},0),[])
    def test_observational_task_feasibility(self):
        goal={'require':['parcel_collected','delivered'],'forbid':['key_collected']}
        self.assertEqual(oracle(expand(0),goal),6)
        self.assertIsNone(oracle(expand(1),goal));self.assertIsNone(oracle(expand(2),goal))


class HostTests(unittest.TestCase):
    def setUp(self):
        self.host=Host([{'model':expand(0)}],[{'id':'t','phase':0,'goal':{'require':['parcel_collected'],'forbid':[]}}],
            {'learning':{'query_budget':2,'symbol_budget':5},'repair_limit':1,'action_budget':40},'cold',io.StringIO())
        self.host.handle({'op':'start_task','task':'t'})
    def call(self,op,**kwargs): return self.host.handle({'op':op,'task':'t',**kwargs})
    def test_acquisition_does_not_complete_goal(self):
        self.call('begin_acquisition');self.call('learn_query',word=['south','take_parcel'])
        self.assertEqual(self.host.progress,0);self.assertEqual(self.host.actions,0)
    def test_acquisition_requires_reset_before_execution(self):
        self.call('begin_acquisition');self.call('learn_query',word=['south','take_parcel']);self.call('end_acquisition',queries=1,symbols=2)
        with self.assertRaises(AssertionError): self.call('step',action='look')
        self.call('restart');self.assertEqual(self.call('step',action='look'),{'output':'room:entry'})
    def test_queries_start_from_reset(self):
        self.call('begin_acquisition');self.call('learn_query',word=['south'])
        self.assertEqual(self.call('learn_query',word=['look']),{'output':['room:entry']})
    def test_query_meter_budget(self):
        self.call('begin_acquisition');self.call('learn_query',word=[]);self.call('learn_query',word=[])
        self.assertEqual(self.call('learn_query',word=[]),{'error':'budget_exhausted'})
    def test_symbol_meter_budget(self):
        self.call('begin_acquisition');self.assertEqual(self.call('learn_query',word=['look']*6),{'error':'budget_exhausted'})
    def test_actual_output_required_for_success(self):
        with self.assertRaises(AssertionError): self.call('end_task',status='success')
    def test_random_cannot_acquire(self):
        self.host.policy='random'
        with self.assertRaises(AssertionError): self.call('begin_acquisition')
    def test_no_repair_before_action(self):
        self.host.policy='repair'
        with self.assertRaises(AssertionError): self.call('begin_acquisition')
    def test_cannot_erase_violation(self):
        self.host.violation=True;self.host.must_restart=True
        with self.assertRaises(AssertionError):self.call('restart')


if __name__=='__main__':unittest.main()
