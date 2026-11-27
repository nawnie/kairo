import ast
import hashlib
import json
from pathlib import Path
import random
import tempfile
import unittest

from kairo_r6a.programs import Experiment,experiment_pool
from kairo_r7.benchmark import check_frozen
from kairo_r7.learn import load
from kairo_r10.freeze import origin,step
from kairo_r10.reference import fit,predict
from kairo_r10.researcher import ContinuingResearcher,challenge
from kairo_r10.temporal import TemporalSpace,canonical

ROOT=Path(__file__).resolve().parents[1]
LIB=load(ROOT/'results/r7/LEARNED_LIBRARY.json')


class ContinuingTests(unittest.TestCase):
    def history(self):
        rng=random.Random(10761)
        spec={'kind':'threshold','feature':'since_reset','threshold':9,'base':[0,1]}
        state=origin()
        records=[]
        for i in range(35):
            exp=Experiment(int(i%11==0),rng.randrange(2),tuple(rng.randrange(2) for _ in range(3)),1+i%2)
            obs,state=step(spec,exp.to_dict(),state)
            records.append((exp,obs))
        return records

    def test_incremental_intervals_match_independent_fit_every_step(self):
        space=TemporalSpace()
        records=[]
        for exp,obs in self.history():
            space.observe(exp,obs)
            records.append((exp,obs))
            expected,counters=fit(records)
            self.assertEqual(space.candidates(),expected)
            self.assertEqual(space.counters,counters)

    def test_prediction_sets_preserve_threshold_correlation(self):
        space=TemporalSpace()
        for exp,obs in self.history(): space.observe(exp,obs)
        self.assertTrue(space.candidates())
        for exp in experiment_pool():
            expected={predict(m,t,exp,space.counters) for m in space.candidates()
                      for t in range(m['threshold_min'],m['threshold_max']+1)}
            self.assertEqual(space.predictions(exp),expected)

    def test_no_fixed_numeric_ceiling_on_learned_thresholds(self):
        space=TemporalSpace()
        spec={'kind':'threshold','feature':'actions','threshold':1201,'base':[0,0]}
        state=origin()
        for _ in range(402):
            exp=Experiment(0,0,(0,0,0),1)
            obs,state=step(spec,exp.to_dict(),state)
            space.observe(exp,obs)
        self.assertTrue(any(m['feature']=='actions' and m['threshold_min']==m['threshold_max']==1201 for m in space.candidates()))

    def test_persistence_recomputes_evidence_and_continues_identically(self):
        records=self.history()
        space=TemporalSpace()
        for exp,obs in records[:20]: space.observe(exp,obs)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'learned.json'
            space.save(path)
            resumed=TemporalSpace.load(path)
            self.assertEqual(resumed.export(),space.export())
            for exp,obs in records[20:]:
                self.assertEqual(resumed.predictions(exp),space.predictions(exp))
                space.observe(exp,obs);resumed.observe(exp,obs)
            self.assertEqual(resumed.export(),space.export())

    def test_tampering_rejected_even_with_recomputed_digest(self):
        space=TemporalSpace()
        for exp,obs in self.history(): space.observe(exp,obs)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'state.json'
            payload=space.export()
            payload['counters']['actions']+=1
            path.write_text(json.dumps(payload))
            with self.assertRaises(ValueError): TemporalSpace.load(path)
            del payload['sha256']
            payload['sha256']=hashlib.sha256(canonical(payload)).hexdigest()
            path.write_text(json.dumps(payload))
            with self.assertRaises(ValueError): TemporalSpace.load(path)

    def test_invalid_observation_does_not_change_temporal_state(self):
        space=TemporalSpace()
        before=space.export()
        with self.assertRaises(ValueError): space.observe(Experiment(0,0,(0,),1),((True,),))
        self.assertEqual(space.export(),before)

    def test_exported_evidence_and_prediction_receipts_are_detached(self):
        space=TemporalSpace()
        exp,obs=self.history()[0]
        space.observe(exp,obs)
        exported=space.export()
        exported['records'][0]['experiment']['actions'][0]=9
        self.assertNotEqual(exported['records'],space.records)
        learner=ContinuingResearcher(experiment_pool(),[],LIB)
        receipt=learner.predict(exp,'test')
        receipt['experiment']['actions'][0]=9
        self.assertNotEqual(receipt['experiment'],learner.predictions[0]['experiment'])

    def test_generic_schedule_has_growing_reset_free_blocks(self):
        starts=[i for i in range(192) if challenge(i).resets]
        self.assertEqual(starts,[0,1,3,7,15,31,63,127])
        self.assertTrue(all(len(challenge(i).actions)==3 for i in range(192)))
        self.assertEqual({challenge(i).reads for i in range(192)},{1,2})

    def test_surprise_refutes_epoch_without_erasing_historical_prediction(self):
        pool=experiment_pool()
        learner=ContinuingResearcher(pool,[],LIB)
        for _ in range(20):
            exp=learner.union.next_experiment()
            if exp is None: break
            learner.predict(exp,'diagnostic')
            learner.observe(exp,tuple((0,)*exp.reads for _ in exp.actions))
        exp=challenge(0)
        issued=learner.predict(exp,'challenge')
        self.assertEqual(issued['status'],'conditional_supported')
        self.assertEqual(issued['value'],((0,),(0,),(0,)))
        learner.observe(exp,((1,),(1,),(1,)))
        self.assertEqual(learner.epoch_status(issued['epoch']),'assumption_refuted')
        self.assertEqual(learner.predictions[issued['id']]['value'],issued['value'])
        self.assertFalse(learner.predictions[issued['id']]['matched'])
        self.assertIn(issued['id'],learner.revocations[-1]['prediction_ids'])
        self.assertFalse(learner.union.candidates)
        self.assertNotEqual(learner.predict(challenge(1),'challenge')['status'],'conditional_supported')

    def test_reversing_mechanism_cannot_silently_fit_one_global_threshold(self):
        space=TemporalSpace()
        spec={'kind':'reversing','feature':'actions','start':9,'stop':21,'base':[0,0]}
        state=origin()
        for i in range(20):
            exp=Experiment(0,i%2,(0,1,0),1+i%2)
            obs,state=step(spec,exp.to_dict(),state)
            space.observe(exp,obs)
        self.assertFalse(space.candidates())

    def test_fixtures_intact_and_learner_has_no_evaluator_import(self):
        self.assertEqual(len(check_frozen(ROOT/'datasets/r10')),3)
        for file in ('researcher.py','temporal.py'):
            tree=ast.parse((ROOT/'kairo_r10'/file).read_text())
            imports=[n.module or '' for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
            self.assertFalse(any(any(word in module for word in ('freeze','benchmark','reference')) for module in imports))


if __name__=='__main__': unittest.main()
