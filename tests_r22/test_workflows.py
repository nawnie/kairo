import json
from pathlib import Path
import tempfile
import unittest
from kairo_r22.evidence import EvidenceLedger
from kairo_r22.file_backend import FileTools,explore
from kairo_r22.file_benchmark import Host
from kairo_r11.reference import execute

ROOT=Path(__file__).resolve().parents[1]
GOAL={'require':['done'],'forbid':[]}


class RankingTests(unittest.TestCase):
    def sample(self):
        ledger=EvidenceLedger(None)
        ledger.observe(['a'],['done'],'query','old')
        ledger.observe(['b','b'],['x','done'],'query','old')
        ledger.observe(['a'],['failed'],'query','new')
        return ledger

    def test_current_refutation_is_demoted_but_retained(self):
        rows=self.sample().candidates(GOAL,12)
        self.assertEqual([r['word'] for r in rows],[['b','b'],['a']])
        self.assertEqual([r['evidence_rank'] for r in rows],[1,2])
        self.assertEqual(rows[1]['current_record_id'],2)

    def test_current_support_is_first(self):
        ledger=self.sample();ledger.observe(['b','b'],['x','done'],'query','new')
        self.assertEqual(ledger.candidates(GOAL,12)[0]['evidence_rank'],0)

    def test_changed_observation_can_restore_refuted_candidate(self):
        ledger=self.sample();ledger.observe(['a'],['done'],'query','later')
        self.assertEqual(ledger.candidates(GOAL,12)[0]['word'],['a'])
        self.assertEqual(ledger.epoch,2)

    def test_shorter_failure_does_not_claim_longer_failure(self):
        ledger=EvidenceLedger(None);ledger.observe(['a','b'],['x','done'],'query','old')
        ledger.observe(['a'],['failed'],'query','new')
        self.assertEqual(ledger.candidates(GOAL,12)[0]['current_evidence'],'unobserved')

    def test_generic_roundtrip_retains_actual_evidence(self):
        original=self.sample().to_dict();restored=EvidenceLedger(None,json.loads(json.dumps(original)))
        self.assertEqual(restored.to_dict(),original);self.assertEqual(restored.facts(),{})


class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.data=ROOT/'datasets/r22';self.cases=json.loads((self.data/'private_file_cases.json').read_text())
        self.case=self.cases[0];self.backend=self.make(self.case,'work')

    def make(self,case,name):
        return FileTools(Path(self.tmp.name)/name,self.data/case['source'],self.data/case['expected'],case['bindings'])

    def perform(self,operations,backend=None):
        backend=backend or self.backend;aliases={v:k for k,v in backend.bindings.items()}
        return [backend.step(aliases[op]) for op in operations]

    def test_both_processing_orders_produce_frozen_bytes(self):
        for middle in (['filter','numbers'],['numbers','filter']):
            self.backend.reset();outputs=self.perform(['ingest',*middle,'aggregate','save','verify'])
            self.assertEqual(outputs[-1],'report_verified')
            self.assertEqual(self.backend.path('report.csv').read_bytes(),(self.data/'expected_A.csv').read_bytes())

    def test_unfiltered_report_is_not_accepted(self):
        outputs=self.perform(['ingest','numbers','aggregate','save','verify'])
        self.assertEqual(outputs[-1],'report_mismatch')

    def test_reingest_invalidates_derived_files(self):
        self.perform(['ingest','filter','numbers','aggregate','save','ingest'])
        self.assertFalse(self.backend.path('report.csv').exists());self.assertFalse(self.backend.path('totals.json').exists())

    def test_reset_preserves_unowned_file(self):
        unrelated=self.backend.root/'keep.txt';unrelated.write_text('preserve')
        self.perform(['ingest']);self.backend.reset()
        self.assertEqual(unrelated.read_text(),'preserve');self.assertEqual(self.backend.snapshot(),{})
        with self.assertRaises(AssertionError):self.backend.path('../outside')

    def test_changed_binding_requires_changed_word(self):
        backend=self.make(self.cases[2],'changed')
        word=['op_3','op_1','op_5','op_4','op_0','op_2']
        self.assertNotEqual([backend.step(a) for a in word][-1],'report_verified')
        backend.reset();self.assertEqual(self.perform(['ingest','filter','numbers','aggregate','save','verify'],backend)[-1],'report_verified')

    def test_output_tampering_rejected(self):
        self.perform(['ingest','filter','numbers','aggregate','save'])
        self.backend.path('report.csv').write_bytes(b'region,revenue\nNorth,0.00\n')
        self.assertEqual(self.perform(['verify']),['report_mismatch'])

    def test_evaluator_state_table_matches_real_operations(self):
        result=explore(self.backend)
        self.assertTrue(result['complete'])
        for word in (['op_3','op_1','op_5','op_4','op_0','op_2'],['op_3','op_1','op_4','op_0','op_2']):
            self.backend.reset();actual=tuple(self.backend.step(a) for a in word)
            self.assertEqual(execute(result['model'],word),actual)

    def test_host_probe_and_execution_are_separate_and_metered(self):
        protocol=json.loads((self.data/'FILE_PROTOCOL.json').read_text())
        host=Host(self.backend,self.make(self.case,'actual'),protocol)
        host.handle({'op':'query','word':['op_3'],'purpose':'validation'})
        host.handle({'op':'restart'})
        self.assertEqual(host.handle({'op':'step','action':'op_4'})['output'],'no_rows')
        self.assertEqual((host.queries,host.symbols,host.probe.meters['resets'],host.steps),(1,1,1,1))

    def test_invalid_numbers_leave_rows_unmodified(self):
        self.perform(['ingest']);rows=self.backend.json_read('rows.json');rows[0]['unit_price']='not currency'
        self.backend.set_json('rows.json',rows,());before=self.backend.snapshot()
        self.assertEqual(self.perform(['numbers']),['invalid_number']);self.assertEqual(self.backend.snapshot(),before)


if __name__=='__main__':unittest.main()
