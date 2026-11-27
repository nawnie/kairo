import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from kairo_r11.model import Model
from kairo_r22.file_backend import FileTools
from kairo_r23.challenges import edits,proposals
from kairo_r23.client import run
from kairo_r23.host import Host

ROOT=Path(__file__).resolve().parents[1]


class ProposalTests(unittest.TestCase):
    def test_edits_derive_from_actual_word_without_semantics(self):
        rows=edits(['z','q','v'])
        self.assertEqual([r['word'] for r in rows],[['q','z','v'],['z','v','q'],['q','v'],['z','v'],['z','q']])

    def test_duplicates_and_identity_are_excluded(self):
        rows=edits(['x','x','x'])
        self.assertEqual([r['word'] for r in rows],[['x','x']])

    def test_random_control_matches_each_edit_length(self):
        word=['a','b','c','d','e','f'];alphabet=word
        a=proposals(word,alphabet,'plan_challenges',4);b=proposals(word,alphabet,'random_challenges',4)
        self.assertEqual([len(r['word']) for r in a],[len(r['word']) for r in b])
        self.assertEqual(sum(len(r['word']) for r in b),60)

    def test_random_is_reproducible(self):
        args=(['a','b','c'],['a','b','c'],'random_challenges',23123)
        self.assertEqual(proposals(*args),proposals(*args))

    def test_caps_and_no_challenge_control(self):
        self.assertEqual(len(edits(list('abcdef'),cap=2)),2)
        self.assertEqual(proposals(['a'],['a'],'retain',0),[])

    def test_frontier_challenges_extend_observed_word_without_semantics(self):
        rows=proposals(['open','begin'],['begin','close','open'],'frontier_challenges',0,cap=2,
                       observed_prefixes=[['open'],['open','begin']])
        self.assertEqual([r['word'] for r in rows],[['open','begin','begin'],['open','begin','close']])
        self.assertTrue(all(r['kind']=='observed_frontier' for r in rows))


class RejectionTests(unittest.TestCase):
    def setup_case(self):
        artifact={'model':Model(('a','b'),(((0,'x'),(0,'done')),)).to_dict(),
            'access_words':[[]],'distinguishing_suffixes':[['a'],['b']]}
        protocol=json.loads((ROOT/'datasets/r23/PROTOCOL.json').read_text())
        boot={'policy':'plan_challenges','protocol':protocol,'ordinal':0,'alphabet':['a','b'],
            'goal':{'require':['done'],'forbid':[]},'retained':artifact}
        base={'status':'success','retained':artifact,'queries':0,'input_symbols':0,
            'actions':[{'action':'a','output':'x','progress':0},{'action':'b','output':'done','progress':1}]}
        calls=[]
        def call(request):
            calls.append(request)
            if request['op']=='query':
                word=request['word']
                observed=['different','x'] if word==['b','a'] else list(Model.from_dict(artifact['model']).run(word))
                return {'outputs':observed}
            return {}
        return boot,base,call,calls

    def test_failed_repair_discards_known_refuted_active_model(self):
        boot,base,call,calls=self.setup_case()
        with patch('kairo_r23.client.task_run',return_value=base),patch('kairo_r23.client.FeedbackLearner') as cls:
            cls.return_value.run.return_value={'model':None,'queries':0,'input_symbols':0}
            result=run(boot,call)
        self.assertEqual(result['status'],'success');self.assertIsNone(result['retained'])
        self.assertEqual(result['model_status'],'refuted_repair_failed')
        self.assertEqual(cls.call_args.args[-1],[['b','a']])

    def test_repair_requires_fresh_feedback_consistency(self):
        boot,base,call,calls=self.setup_case()
        with patch('kairo_r23.client.task_run',return_value=base),patch('kairo_r23.client.FeedbackLearner') as cls:
            cls.return_value.run.return_value={**copy.deepcopy(boot['retained']),'queries':0,'input_symbols':0,
                'task_feedback':{'all_consistent':False}}
            result=run(boot,call)
        self.assertIsNone(result['retained']);self.assertIsNone(result['repair_validation'])

    def test_repair_validation_mismatch_rejects_candidate(self):
        boot,base,call,calls=self.setup_case()
        def wrapped(request):
            response=call(request)
            if request.get('purpose')=='validation':return {'outputs':['x','failed']}
            return response
        with patch('kairo_r23.client.task_run',return_value=base),patch('kairo_r23.client.FeedbackLearner') as cls:
            cls.return_value.run.return_value={**copy.deepcopy(boot['retained']),'queries':0,'input_symbols':0,
                'task_feedback':{'all_consistent':True}}
            result=run(boot,wrapped)
        self.assertIsNone(result['retained']);self.assertFalse(result['repair_validation']['accepted'])


class HostTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        data=ROOT/'datasets/r23';case=json.loads((data/'private_cases.json').read_text())[0]
        make=lambda name:FileTools(Path(self.tmp.name)/name,data/case['source'],data/case['expected'],case['bindings'])
        self.host=Host(make('probe'),make('actual'),json.loads((data/'PROTOCOL.json').read_text()))

    def test_acquisition_stage_counts_reset_but_total_is_retained(self):
        for i in range(2):
            self.host.handle({'op':'begin_acquisition'})
            self.host.handle({'op':'query','word':['op_3'],'purpose':'acquisition'})
            self.host.handle({'op':'end_acquisition','queries':1,'symbols':1})
        self.assertEqual(self.host.aq,2)
        with self.assertRaises(AssertionError):self.host.handle({'op':'begin_acquisition'})

    def test_challenge_cannot_mutate_checkpointed_actual_files(self):
        self.host.handle({'op':'restart'});self.host.handle({'op':'step','action':'op_3'})
        self.host.handle({'op':'task_checkpoint'});checkpoint=self.host.actual.snapshot()
        self.host.handle({'op':'query','word':['op_3','op_1'],'purpose':'challenge'})
        self.assertEqual(self.host.actual.snapshot(),checkpoint)
        with self.assertRaises(AssertionError):self.host.handle({'op':'step','action':'op_1'})

    def test_challenges_require_checkpoint_and_obey_budget(self):
        with self.assertRaises(AssertionError):self.host.handle({'op':'query','word':[],'purpose':'challenge'})
        self.host.handle({'op':'task_checkpoint'})
        for _ in range(16):self.host.handle({'op':'query','word':[],'purpose':'challenge'})
        with self.assertRaises(AssertionError):self.host.handle({'op':'query','word':[],'purpose':'challenge'})


if __name__=='__main__':unittest.main()
