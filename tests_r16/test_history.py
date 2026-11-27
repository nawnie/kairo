import copy
import io
import unittest
from kairo_r11.model import Model
from kairo_r15.client import digest
from kairo_r15.environment import expand
from kairo_r16.history import History
from kairo_r16.benchmark import ChallengeHost


def artifact(output,action='a'):
    return {'model':Model((action,),(((0,output),),)).to_dict()}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.h=History(2);self.goal={'require':['success'],'forbid':[]}
        self.good=artifact('success');self.bad=artifact('blocked')
    def test_recovers_old_plan(self):
        self.h.add(self.good);self.h.add(self.bad)
        self.assertEqual(self.h.candidates(self.bad,self.goal,40),[{'word':['a'],'source_learning_hashes':[digest(self.good)]}])
    def test_current_is_excluded(self):
        self.h.add(self.good);self.assertEqual(self.h.candidates(self.good,self.goal,40),[])
    def test_inapplicable_history(self):
        self.h.add(self.bad);self.assertEqual(self.h.candidates(self.good,self.goal,40),[])
    def test_forbidden_goal_respected(self):
        self.h.add(self.good);self.assertEqual(self.h.candidates(self.bad,{**self.goal,'forbid':['success']},40),[])
    def test_model_unique_refresh(self):
        self.h.add(self.good);self.h.add(self.bad);new={**self.good,'queries':7};self.h.add(new)
        self.assertEqual(self.h.artifacts,[self.bad,new])
    def test_bounded_retention(self):
        self.h.add(self.good);self.h.add(self.bad);self.h.add(artifact('other'))
        self.assertEqual(len(self.h.artifacts),2);self.assertNotIn(self.good,self.h.artifacts)
    def test_no_model_ignored(self):
        self.h.add({'model':None});self.assertEqual(self.h.artifacts,[])
    def test_no_artifact_mutation(self):
        old=copy.deepcopy(self.good);self.h.add(self.good);self.h.candidates(self.bad,self.goal,40)
        self.assertEqual(old,self.good)
    def test_budget_respected(self):
        self.h.add(self.good);self.assertEqual(self.h.candidates(self.bad,self.goal,0),[])
    def test_duplicate_words_combine_sources(self):
        other=artifact('success');other['model']['transitions'].append([[1,'other']])
        self.h.add(self.good);self.h.add(other)
        self.assertEqual(len(self.h.candidates(self.bad,self.goal,40)),1)
        self.assertEqual(len(self.h.candidates(self.bad,self.goal,40)[0]['source_learning_hashes']),2)


class ChallengeTests(unittest.TestCase):
    def setUp(self):
        self.host=ChallengeHost([{'model':expand(0)}],[{'id':'t','phase':0,'goal':{'require':['parcel_collected'],'forbid':[]}}],
            {'learning':{'query_budget':10,'symbol_budget':100},'repair_limit':1,'action_budget':40,
             'challenge_queries':1,'challenge_symbols':6},'history',io.StringIO())
        self.call('start_task')
    def call(self,op,**kwargs):return self.host.handle({'op':op,'task':'t',**kwargs})
    def test_query_cannot_complete_execution(self):
        self.call('challenge_query',word=['south','take_parcel'],predicted=['moved','parcel_collected'])
        self.assertEqual(self.host.progress,0);self.assertEqual(self.host.actions,0)
    def test_requires_restart(self):
        self.call('challenge_query',word=['south'],predicted=['moved'])
        with self.assertRaises(AssertionError):self.call('step',action='look')
        self.call('restart');self.assertEqual(self.call('step',action='look'),{'output':'room:entry'})
    def test_mismatch_allows_zero_action_repair(self):
        self.call('challenge_query',word=['look'],predicted=['wrong'])
        self.assertEqual(self.call('begin_acquisition'),{'acquisition':1})
    def test_agreement_does_not_allow_zero_action_repair(self):
        self.call('challenge_query',word=['look'],predicted=['room:entry'])
        with self.assertRaises(AssertionError):self.call('begin_acquisition')
    def test_query_quota(self):
        self.call('challenge_query',word=['look'],predicted=['room:entry'])
        with self.assertRaises(AssertionError):self.call('challenge_query',word=['look'],predicted=['room:entry'])
    def test_symbol_quota(self):
        with self.assertRaises(AssertionError):self.call('challenge_query',word=['look']*7,predicted=['room:entry']*7)
    def test_old_policy_cannot_probe(self):
        self.host.policy='repair'
        with self.assertRaises(AssertionError):self.call('challenge_query',word=['look'],predicted=['room:entry'])
    def test_one_repair_shared_between_triggers(self):
        self.host.task_acquisitions=1
        with self.assertRaises(AssertionError):self.call('challenge_query',word=['look'],predicted=['wrong'])
    def test_observed_mismatch_stops_batch(self):
        self.host.protocol['challenge_queries']=2
        self.call('challenge_query',word=['look'],predicted=['wrong'])
        with self.assertRaises(AssertionError):self.call('challenge_query',word=['look'],predicted=['wrong'])


if __name__=='__main__':unittest.main()
