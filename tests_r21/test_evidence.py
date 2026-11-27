import copy
import io
import json
from pathlib import Path
import unittest
from kairo_r19.client import raw
from kairo_r20.benchmark import Host
from kairo_r21.evidence import Ledger
from kairo_r21.client import run
from kairo_r21.replay import replay

ROOT=Path(__file__).resolve().parents[1]
MACRO={'prefix':['enter'],'repeat':'inspect','suffix':['exit'],'suffix_outputs':['ok']}


class EvidenceTests(unittest.TestCase):
    def observe(self,ledger,n,value=True):
        ledger.observe(raw(MACRO,n),['entered']+['seen']*n+['ok' if value else 'failed'],'query','t')

    def test_goal_validation_refutes_old_conditional_profile(self):
        ledger=Ledger(MACRO);self.observe(ledger,2);self.observe(ledger,4)
        ledger.register({'status':'conditional_monotonic','threshold':None},{'task':'t'})
        self.observe(ledger,3,False)
        self.assertEqual(ledger.hypotheses[0]['status'],'refuted')
        self.assertEqual(ledger.hypotheses[0]['witness']['count'],3)

    def test_register_checks_all_existing_evidence(self):
        ledger=Ledger(MACRO);self.observe(ledger,3,False)
        ledger.register({'status':'conditional_monotonic','threshold':None},{'task':'t'})
        self.assertEqual(ledger.hypotheses[0]['status'],'refuted')

    def test_unknown_gap_is_not_interpolated(self):
        ledger=Ledger(MACRO);self.observe(ledger,0);self.observe(ledger,2)
        self.assertIsNone(ledger.predict(1));self.assertEqual(len(ledger.profile()['contiguous_observed_runs']),2)

    def test_contiguous_runs_are_lossless(self):
        ledger=Ledger(MACRO)
        for n in range(5):self.observe(ledger,n,n<3)
        restored={str(n):row['value'] for row in ledger.profile()['contiguous_observed_runs'] for n in range(row['start'],row['end']+1)}
        self.assertEqual(restored,{k:v['value'] for k,v in ledger.profile()['observed'].items()})

    def test_shared_prefix_conflict_across_different_words(self):
        ledger=Ledger(MACRO);ledger.observe(['a','b'],['x','y'],'query','first')
        ledger.observe(['a','c'],['z','w'],'query','second')
        self.assertEqual(ledger.epoch,1);self.assertEqual(ledger.conflicts[0]['prefix'],['a'])
        self.assertEqual(len(ledger.records),2)

    def test_epoch_change_stales_hypothesis_and_keeps_old_evidence(self):
        ledger=Ledger(MACRO);self.observe(ledger,1)
        ledger.register({'status':'conditional_monotonic','threshold':None},{'task':'t'})
        self.observe(ledger,1,False)
        self.assertEqual(ledger.hypotheses[0]['status'],'stale');self.assertEqual(ledger.predict(1),False)
        self.assertEqual(ledger.records[0]['epoch'],0);self.assertEqual(ledger.records[1]['epoch'],1)

    def test_artifact_roundtrip_preserves_provenance(self):
        ledger=Ledger(MACRO);self.observe(ledger,2)
        value=json.loads(json.dumps(ledger.to_dict()));restored=Ledger(MACRO,value)
        self.assertEqual(restored.to_dict(),value)

    def test_tampered_projection_rejected(self):
        ledger=Ledger(MACRO);self.observe(ledger,2);value=ledger.to_dict()
        value['profile']['observed']['2']['value']=False
        with self.assertRaises(AssertionError):Ledger(MACRO,value)

    def test_candidate_adapts_to_new_goal_by_observed_prefix(self):
        ledger=Ledger(MACRO);ledger.observe(['a','b','c'],['first','second','third'],'query','old')
        candidate=ledger.candidates({'require':['first','second'],'forbid':[]},40)[0]
        self.assertEqual(candidate['word'],['a','b']);self.assertEqual(candidate['record_id'],0)

    def test_candidate_stops_before_post_goal_forbidden_output(self):
        ledger=Ledger(MACRO);ledger.observe(['a','b'],['done','bad'],'query','old')
        self.assertEqual(ledger.candidates({'require':['done'],'forbid':['bad']},40)[0]['word'],['a'])

    def test_forbidden_prefix_never_becomes_candidate(self):
        ledger=Ledger(MACRO);ledger.observe(['a','b'],['bad','done'],'query','old')
        self.assertFalse(ledger.candidates({'require':['done'],'forbid':['bad']},40))

    def test_saved_r20_profiles_have_five_observed_refutations(self):
        result=replay(ROOT);self.assertEqual(result['refuted_profiles'],5)
        self.assertEqual(result['new_environment_queries'],0)

    def fixture(self,policy,memory,phase=1):
        data=ROOT/'datasets/r21';load=lambda n:json.loads((data/n).read_text())
        schedule=load('private_schedules.json')[0];task=schedule['tasks'][3]
        boot={'task':task['id'],'goal':task['goal'],'alphabet':schedule['worlds'][phase]['alphabet'],
            'protocol':load('PROTOCOL.json'),'retained':load('INITIAL_LEARNING.json'),'macro':load('MACRO.json'),
            'policy':policy,'memory':memory}
        host=Host(schedule['worlds'][phase],boot['protocol'],'hybrid',io.StringIO())
        return boot,host

    def stale_memory(self):
        macro=json.loads((ROOT/'datasets/r21/MACRO.json').read_text())['macro'];ledger=Ledger(macro)
        from kairo_r11.reference import execute
        schedule=json.loads((ROOT/'datasets/r21/private_schedules.json').read_text())[0]
        word=raw(macro,6);ledger.observe(word,list(execute(schedule['worlds'][0],word)),'query','old')
        return ledger.to_dict()

    def test_validated_memory_recovers_from_stale_candidate(self):
        boot,host=self.fixture('validated_memory',self.stale_memory());result=run(boot,host.handle)
        self.assertEqual(result['status'],'success');self.assertFalse(result['archive_attempts'][0]['accepted'])
        self.assertEqual(result['new_epoch_conflicts'],1)

    def test_unchecked_memory_preserves_actual_failure(self):
        boot,host=self.fixture('unchecked_memory',self.stale_memory());result=run(boot,host.handle)
        self.assertEqual(result['status'],'plan_failed');self.assertEqual(host.queries,0)
        self.assertNotEqual(result['archive_predicted_outputs'],result['actual_reset_execution_outputs'])

    def test_restored_memory_success_still_queries_current_world(self):
        boot,host=self.fixture('validated_memory',self.stale_memory(),phase=0);result=run(boot,host.handle)
        self.assertEqual(result['status'],'success');self.assertEqual(host.queries,1);self.assertEqual(host.resets,1)


if __name__=='__main__':unittest.main()
