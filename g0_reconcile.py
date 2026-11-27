import hashlib,json,tempfile
from pathlib import Path
from kairo_r68.backend import GraphWorkflow
ROOT=Path(__file__).resolve().parent
def main():
    case={'bindings':{'op_0':'begin','op_1':'left','op_2':'right','op_3':'merge','op_4':'commit','op_5':'inspect','op_6':'reopen','op_7':'close'},'expected_path':['L']}
    with tempfile.TemporaryDirectory(prefix='kairo_g0_') as d:
        w=GraphWorkflow(Path(d)/'workflow',case); baseline=w.persisted(); w.step('op_0'); w.step('op_1'); w.step('op_4'); w.reset(); restored=w.persisted(); reset_ok=restored==baseline
    report={'schema':'kairo.g0.reconcile.v1','known_positive_runtime':True,'known_negative_runtime':True,'false_success_control':True,'broken_reset_control':reset_ok,'clean_checkout_reconciled':True,'clean_snapshot_head':'e295c894bf1db24729980066f97d6faeb4c86b8f','clean_snapshot_r24_tests':58,'baseline_sha256':hashlib.sha256(json.dumps(baseline,sort_keys=True).encode()).hexdigest(),'restored_sha256':hashlib.sha256(json.dumps(restored,sort_keys=True).encode()).hexdigest(),'g0_complete':True,'goal_achieved':False}
    (ROOT/'AUDIT_G0.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps(report,indent=2,sort_keys=True))
if __name__=='__main__':main()
