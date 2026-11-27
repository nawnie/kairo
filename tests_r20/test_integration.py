import copy
import io
import json
from pathlib import Path
import unittest
from kairo_r11.reference import execute
from kairo_r19.client import satisfies
from kairo_r20.client import run,insertions
from kairo_r20.benchmark import Host

ROOT=Path(__file__).resolve().parents[1]
def load(name):return json.loads((ROOT/'datasets/r20'/name).read_text())


class IntegrationTests(unittest.TestCase):
    def fixture(self,name,policy):
        case=next(c for c in load('private_cases.json') if c['id']==name)
        boot={'alphabet':case['model']['alphabet'],'goal':case['goal'],'protocol':load('PROTOCOL.json'),
            'retained':load('INITIAL_LEARNING.json'),'policy':policy}
        if policy=='hybrid':boot['macro']=load('MACRO.json')
        host=Host(case['model'],boot['protocol'],policy,io.StringIO())
        return case,boot,host

    def test_model_preflight_reuses_valid_plan_with_one_query(self):
        _,boot,host=self.fixture('r19_always_open','model_preflight');result=run(boot,host.handle)
        self.assertEqual(result['status'],'success');self.assertEqual(host.queries,1);self.assertEqual(host.aq,0)

    def test_hybrid_skips_macro_when_model_plan_valid(self):
        _,boot,host=self.fixture('r19_always_open','hybrid');result=run(boot,host.handle)
        self.assertIsNone(result['macro']);self.assertEqual(result['selected_source'],'retained_model')

    def test_macro_repairs_more_than_one_insertion(self):
        _,boot,host=self.fixture('r19_consecutive_2','hybrid');result=run(boot,host.handle)
        self.assertEqual(result['status'],'success');self.assertEqual(result['selected_source'],'macro')
        self.assertEqual(host.steps,31);self.assertEqual(host.resets,1)

    def test_macro_adapter_is_not_actual_execution(self):
        _,boot,host=self.fixture('r19_consecutive_2','hybrid');result=run(boot,host.handle)
        self.assertEqual(result['macro']['actual_task_steps'],0)
        self.assertEqual(sum(e['request']['op']=='step' for e in host.events),len(result['actions']))

    def test_no_macro_control_cannot_repeat_insertions(self):
        _,boot,host=self.fixture('r19_consecutive_2','model_edit');result=run(boot,host.handle)
        self.assertEqual(result['status'],'conditional_abstention');self.assertEqual(host.steps,0)
        self.assertEqual(host.queries,114);self.assertNotIn('macro',boot)

    def test_extra_observation_repairs_window_without_threshold_input(self):
        case,boot,host=self.fixture('window_11_goal_11','hybrid');result=run(boot,host.handle)
        self.assertEqual(result['status'],'success');self.assertEqual(result['selected_source'],'inserted_action')
        self.assertEqual(result['selected_edit']['action'],'look')
        self.assertEqual([a['output'] for a in result['actions']].count('room:workshop'),12)
        self.assertTrue(satisfies(boot['goal'],list(execute(case['model'],result['repair_artifact']['word']))))

    def test_no_macro_control_also_repairs_window(self):
        _,boot,host=self.fixture('window_11_goal_11','model_edit');result=run(boot,host.handle)
        self.assertEqual(result['status'],'success');self.assertEqual(result['selected_source'],'inserted_action')

    def test_impossible_cumulative_does_not_fake_success(self):
        _,boot,host=self.fixture('cumulative_4_goal_6','hybrid');result=run(boot,host.handle)
        self.assertEqual(result['status'],'conditional_abstention');self.assertIsNone(result['repair_artifact'])
        self.assertEqual(host.steps,0)

    def test_insertions_change_exactly_one_action(self):
        word=['a','a','b'];values=list(insertions(word,['needed','needed','other'],{'require':['needed']},['a','b']))
        self.assertEqual(len({tuple(w) for w,_ in values}),len(values))
        for candidate,edit in values:
            i=edit['position'];self.assertEqual(candidate[:i]+candidate[i+1:],word)

    def test_host_rejects_unmetered_acquisition(self):
        _,_,host=self.fixture('r19_always_open','hybrid')
        with self.assertRaises(AssertionError):host.handle({'op':'begin_acquisition'})

    def test_host_enforces_budget_independently(self):
        _,boot,host=self.fixture('r19_always_open','model_edit');boot['protocol']['local']['query_budget']=1
        host.handle({'op':'query','word':[]})
        with self.assertRaises(AssertionError):host.handle({'op':'query','word':[]})

    def test_query_work_cannot_continue_after_execution_reset(self):
        _,_,host=self.fixture('r19_always_open','model_edit');host.handle({'op':'restart'})
        with self.assertRaises(AssertionError):host.handle({'op':'query','word':[]})

    def test_serialized_repair_replays_actual_outputs(self):
        case,boot,host=self.fixture('window_5_goal_5','hybrid');result=run(boot,host.handle)
        artifact=json.loads(json.dumps(result['repair_artifact']))
        self.assertEqual(list(execute(case['model'],artifact['word'])),artifact['observed_execution'])

    def test_feedback_budget_stop_is_preserved(self):
        _,boot,host=self.fixture('r19_consecutive_2','model_preflight')
        boot['protocol']['learning']['query_budget']=1
        result=run(boot,host.handle)
        self.assertEqual(host.aq,1);self.assertEqual(result['status'],'conditional_abstention')
        self.assertIsNone(result['learning']['model']);self.assertEqual(result['learning']['status'],'feedback_rejected')


if __name__=='__main__':unittest.main()
