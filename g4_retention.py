import json,tempfile
from pathlib import Path
from kairo_r68.experiment import cases
from kairo_r68.backend import GraphWorkflow
ROOT=Path(__file__).resolve().parent
def plan(case,path):
    inv={v:k for k,v in case['bindings'].items()}; side=inv['left' if path==['L'] else 'right']; return [inv['begin'],side,side,inv['merge'],inv['inspect'],inv['commit'],inv['close']]
def run_case(case,path,root):
    c={**case,'expected_path':path}; w=GraphWorkflow(root,c); out=[w.step(a) for a in plan(c,path)]; return {'outputs':out,'artifact':w.persisted(),'artifact_correct':w.persisted()==c['final_expected'],'completed':out[-2:]==['committed','graph_closed']}
def main():
    case=cases()[0]; with_dir=tempfile.TemporaryDirectory(prefix='kairo_g4_')
    with with_dir as d:
        root=Path(d); a=run_case(case,['L'],root/'A'); b=run_case(case,['R'],root/'B'); returned=run_case(case,['L'],root/'return_A'); unfamiliar=run_case(case,['R'],root/'unfamiliar')
    report={'schema':'kairo.g4.retention.v1','context_A':a,'context_B':b,'return_to_A':returned,'unfamiliar_composition':unfamiliar,'retention_preserved':a['completed'] and returned['completed'],'reversal_observed':b['completed'] and returned['completed'],'independent_learner_scored':False,'goal_achieved':False}; (ROOT/'verification/AUDIT_G4.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({'retention_preserved':report['retention_preserved'],'reversal_observed':report['reversal_observed'],'independent_learner_scored':False},sort_keys=True))
if __name__=='__main__':main()
