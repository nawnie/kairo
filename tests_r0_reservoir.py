import json, unittest
from kairo_r0.reservoir import ReservoirReadout
from kairo_r0.reservoir_experiment import run
class ReservoirTests(unittest.TestCase):
    def test_round_trip_exact(self):
        m=ReservoirReadout(size=4,seed=3).fit([0,1,0,1,1,0],[0,1,0,1,1,0],1)
        r=ReservoirReadout.from_json(json.loads(json.dumps(m.to_json())))
        self.assertEqual(m.predict_sequence([0,1,0,1]),r.predict_sequence([0,1,0,1]))
    def test_receipt_fields(self):
        x=run('delayed',11); self.assertTrue(x['reload_exact']); self.assertGreater(x['parameters'],0); self.assertGreater(x['samples'],0)
if __name__=='__main__': unittest.main()
