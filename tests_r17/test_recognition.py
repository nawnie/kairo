import io
import unittest
from kairo_r11.model import Model
from kairo_r15.client import digest
from kairo_r15.environment import expand
from kairo_r17.recognize import distinguish,transition_cover,recognize
from kairo_r17.benchmark import RecognitionHost


def artifact(model):return {'model':model.to_dict()}


class RecognitionTests(unittest.TestCase):
    def setUp(self):
        self.a=Model(('a','b'),(((0,'same'),(0,'old')),))
        self.b=Model(('a','b'),(((0,'same'),(0,'new')),))
        self.goal={'require':['same'],'forbid':[]}
        self.protocol={'discrimination_queries':16,'discrimination_symbols':512,
            'guard_queries':256,'guard_symbols':4096,'recognition_word_limit':64}
        self.calls=[]
    def choose(self,models,target,guarded=False,word=('a',),observed=('same',)):
        def query(kind,word):self.calls.append((kind,word));return target.run(word)
        return recognize([artifact(m) for m in models],self.goal,40,word,observed,query,self.protocol,guarded)
    def test_shortest_distinction(self):self.assertEqual(distinguish(self.a,self.b),('b',))
    def test_equal_models_have_no_witness(self):self.assertIsNone(distinguish(self.a,self.a))
    def test_distinction_can_require_state_change(self):
        a=Model(('x',),(((1,'same'),),((1,'left'),)))
        b=Model(('x',),(((1,'same'),),((1,'right'),)))
        self.assertEqual(distinguish(a,b),('x','x'))
    def test_equivalent_extra_state(self):
        other=Model(('a','b'),(((1,'same'),(0,'old')),((0,'same'),(1,'old'))))
        self.assertIsNone(distinguish(self.a,other))
    def test_alphabet_must_match(self):
        with self.assertRaises(ValueError):distinguish(self.a,Model(('x',),(((0,'o'),),)))
    def test_cover_contains_access_and_edges(self):
        m=Model(('x',),(((1,'first'),),((1,'next'),)))
        self.assertEqual(transition_cover(m),[(),('x',),('x','x')])
    def test_trigger_rejects_all(self):
        selected,record=self.choose([self.a],self.b,observed=['wrong'])
        self.assertIsNone(selected);self.assertEqual(record['status'],'no_compatible_archive_fallback');self.assertEqual(self.calls,[])
    def test_actual_query_selects_candidate(self):
        selected,record=self.choose([self.a,self.b],self.b)
        self.assertEqual(selected,artifact(self.b));self.assertEqual(record['discrimination_queries'],1)
    def test_unknown_response_rejects_pool(self):
        novel=Model(('a','b'),(((0,'same'),(0,'novel')),))
        selected,record=self.choose([self.a,self.b],novel)
        self.assertIsNone(selected);self.assertEqual(record['probes'][0]['survivors'],[])
    def test_no_discrimination_budget_falls_back(self):
        self.protocol['discrimination_queries']=0
        selected,record=self.choose([self.a,self.b],self.a)
        self.assertIsNone(selected);self.assertEqual(record['status'],'discrimination_budget_fallback')
    def test_single_candidate_is_not_world_proof(self):
        selected,record=self.choose([self.a],self.b)
        self.assertEqual(selected,artifact(self.a));self.assertEqual(self.calls,[])
    def test_guard_rejects_single_wrong_candidate(self):
        selected,record=self.choose([self.a],self.b,True)
        self.assertIsNone(selected);self.assertEqual(record['status'],'guard_mismatch_fallback')
    def test_guard_reuses_only_current_observation(self):
        selected,record=self.choose([self.a],self.a,True)
        self.assertNotIn(('guard',['a']),self.calls)
        self.assertIn(('guard',['b']),self.calls);self.assertEqual(selected,artifact(self.a))
    def test_guard_quota_acceptance_is_explicitly_provisional(self):
        self.protocol['guard_queries']=0
        selected,record=self.choose([self.a],self.b,True)
        self.assertIsNotNone(selected);self.assertEqual(record['status'],'provisional_guard_budget_accept')
    def test_empty_library_falls_back(self):
        selected,record=self.choose([],self.a)
        self.assertIsNone(selected)


class HostTests(unittest.TestCase):
    def setUp(self):
        self.h=RecognitionHost([{'model':expand(0)}],[{'id':'t','phase':0,'goal':{'require':['parcel_collected'],'forbid':[]}}],
            {'learning':{'query_budget':10,'symbol_budget':100},'repair_limit':1,'action_budget':40,
             'challenge_queries':4,'challenge_symbols':160,'recognition_limit':1,
             'discrimination_queries':1,'discrimination_symbols':6,'guard_queries':1,'guard_symbols':6,'recognition_word_limit':6},
            'guarded',io.StringIO());self.call('start_task');self.call('step',action='look')
    def call(self,op,**kwargs):return self.h.handle({'op':op,'task':'t',**kwargs})
    def test_recognition_observations_are_not_execution(self):
        self.call('begin_recognition');self.call('recognition_query',kind='guard',word=['south','take_parcel'])
        self.assertEqual(self.h.progress,0);self.assertEqual(self.h.actions,1)
    def test_explicit_restart_required_even_zero_queries(self):
        self.call('begin_recognition');self.call('end_recognition',selected_hash='saved',status='provisional')
        with self.assertRaises(AssertionError):self.call('step',action='look')
        self.call('restart');self.assertEqual(self.call('step',action='look'),{'output':'room:entry'})
    def test_one_recognition_attempt(self):
        self.call('begin_recognition');self.call('end_recognition',selected_hash=None,status='fallback')
        with self.assertRaises(AssertionError):self.call('begin_recognition')
    def test_guard_meter_enforced(self):
        self.call('begin_recognition');self.call('recognition_query',kind='guard',word=['look'])
        with self.assertRaises(AssertionError):self.call('recognition_query',kind='guard',word=['look'])
    def test_discrimination_policy_has_no_guard(self):
        self.h.policy='discriminate';self.call('begin_recognition')
        with self.assertRaises(AssertionError):self.call('recognition_query',kind='guard',word=['look'])
    def test_full_acquisition_remains_after_switch(self):
        self.call('begin_recognition');self.call('end_recognition',selected_hash='saved',status='provisional');self.call('restart')
        self.assertEqual(self.call('begin_acquisition'),{'acquisition':1})
    def test_no_execution_during_recognition(self):
        self.call('begin_recognition')
        with self.assertRaises(AssertionError):self.call('step',action='look')


if __name__=='__main__':unittest.main()
