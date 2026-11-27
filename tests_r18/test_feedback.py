import unittest
from unittest.mock import patch
from kairo_r11.model import Model
from kairo_r13.screen import ScreenedLearner
from kairo_r18.feedback import FeedbackLearner
from kairo_r18.environment import step,expand
from kairo_r15.environment import INITIAL


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.protocol={'query_budget':1000,'symbol_budget':10000,'round_budget':10,'middle_depth':0,
            'random_probes':0,'random_max_length':10,'seed':1}
        self.seeds={'policy':'cold','access_words':[],'suffixes':[]};self.calls=[]
    def query(self,word):
        self.calls.append(tuple(word));return ['changed' if i>=4 else 'same' for i,_ in enumerate(word)]
    def learner(self,words):return FeedbackLearner(['x'],self.query,self.protocol,self.seeds,100,words)
    def test_baseline_can_miss_long_failure(self):
        result=ScreenedLearner(['x'],self.query,self.protocol,self.seeds,100).run()
        self.assertNotEqual(Model.from_dict(result['model']).run('xxxxx'),tuple(self.query('xxxxx')))
    def test_priority_failure_refines_model(self):
        result=self.learner([list('xxxxx')]).run()
        self.assertEqual(Model.from_dict(result['model']).run('xxxxx'),tuple(self.query('xxxxx')))
        self.assertTrue(result['task_feedback']['all_consistent'])
        self.assertTrue(any(e['type']=='task_feedback_check' and e['mismatch'] for e in result['events']))
    def test_words_are_reobserved(self):
        self.learner([list('xxxxx')]).run();self.assertIn(tuple('xxxxx'),self.calls)
    def test_words_deduplicated(self):
        self.assertEqual(self.learner([['x'],['x']]).priority_words,[('x',)])
    def test_incompatible_word_rejected(self):
        with self.assertRaises(ValueError):self.learner([['unknown']])
    def test_priority_observations_count_in_budget(self):
        result=self.learner([list('xxxxx')]).run()
        self.assertEqual(result['queries'],len(self.calls));self.assertEqual(result['input_symbols'],sum(map(len,self.calls)))
    def test_rejected_candidate_preserved(self):
        learner=self.learner([['x']]);learner.cache[('x',)]=('actual',)
        wrong=Model(('x',),(((0,'wrong'),),)).to_dict()
        with patch.object(ScreenedLearner,'run',return_value={'model':wrong,'status':'budget_stop'}):result=learner.run()
        self.assertIsNone(result['model']);self.assertEqual(result['rejected_model'],wrong)
        self.assertEqual(result['status'],'feedback_rejected')
    def test_unchecked_feedback_cannot_validate_model(self):
        learner=self.learner([['x']]);model=Model(('x',),(((0,'same'),),)).to_dict()
        with patch.object(ScreenedLearner,'run',return_value={'model':model,'status':'budget_stop'}):result=learner.run()
        self.assertFalse(result['task_feedback']['checks'][0]['freshly_observed']);self.assertIsNone(result['model'])
    def test_no_labels_survive_acquisition_boundary(self):
        one=self.learner([['x']]);two=self.learner([['x']]);one.ask(('x',))
        self.assertNotIn(('x',),two.cache)


class HiddenStateTests(unittest.TestCase):
    def walk(self,words,threshold=3):
        state=(INITIAL,0,False);outputs=[]
        for a in words:state,o=step(state,a,threshold);outputs.append(o)
        return state,outputs
    def test_latch_is_not_announced(self):
        state,outputs=self.walk(['east','south']+['look']*3)
        self.assertTrue(state[2]);self.assertEqual(outputs[-3:],['room:workshop']*3)
    def test_intervening_action_resets_counter(self):
        state,_=self.walk(['east','south','look','look','take_parcel','look'])
        self.assertFalse(state[2]);self.assertEqual(state[1],1)
    def test_latch_persists_after_other_actions(self):
        state,_=self.walk(['east','south']+['look']*3+['east','look'])
        self.assertTrue(state[2])
    def test_latch_blocks_lower_route(self):
        _,outputs=self.walk(['east','south']+['look']*3+['east','north'])
        self.assertEqual(outputs[-1],'blocked')
    def test_reset_removes_latch(self):
        _,outputs=self.walk(['east','south','east','north'])
        self.assertEqual(outputs[-1],'moved')
    def test_extra_state_is_expanded(self):
        self.assertGreater(len(expand(3)['transitions']),36)


if __name__=='__main__':unittest.main()
