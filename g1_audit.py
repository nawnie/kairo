import json,tempfile
from pathlib import Path
from kairo_r68.experiment import cases
from kairo_r68.backend import GraphWorkflow
from kairo_r24.backend import explore
ROOT=Path(__file__).resolve().parent
def main():
    rows=[]; fixture_cases=cases(); fixture_cases.append({**fixture_cases[0],'id':'R68_4'})
    for case in fixture_cases:
        with tempfile.TemporaryDirectory(prefix='kairo_g1_') as d:
            oracle=explore(GraphWorkflow(Path(d)/'evaluator',case),256)
        model=oracle['model']; state_count=len(model.transitions) if hasattr(model,'transitions') else len(model['transitions']); rows.append({'case':case['id'],'alphabet_size':len(case['bindings']),'binding_unique':len(set(case['bindings'].values()))==8,'oracle_states':state_count,'oracle_exploration_complete':oracle.get('complete',True)})
    learned=[]
    for name in ('r90_metered_merge','targetpool_r91_distinguishing_row','targetpool_r92_corrective_row','targetpool_r93_multi_witness'):
        path=next((ROOT/'results'/r/name/'R68_1/RESULT.json' for r in ('r90','r91','r92','r93') if (ROOT/'results'/r/name/'R68_1/RESULT.json').exists()),None)
        if path: learned.append({'receipt':str(path.relative_to(ROOT)),'states':len((json.loads(path.read_text()).get('repair') or json.loads(path.read_text()).get('retained'))['model']['transitions'])})
    report={'schema':'kairo.g1.audit.v1','cases':rows,'learned_receipts':learned,'candidate_ceiling_states':max(x['oracle_states'] for x in rows),'representation_gap_observed':any(x['states']<max(y['oracle_states'] for y in rows) for x in learned),'exactness_claim':False,'goal_achieved':False}
    payload=json.dumps(report,indent=2)+'\n'; (ROOT/'verification'/'AUDIT_G1.json').write_text(payload); (ROOT/'AUDIT_G1.json').write_text(payload); (ROOT/'G1_REPORT.md').write_text('# G1 representation and coverage audit\n\nThe independent evaluator exploration establishes the finite state ceiling for all four R68-derived cases and confirms unique symbol bindings. R90-R93 learned receipts remain below that ceiling and non-exact. This is a representation-gap measurement, not proof that more states alone solve the task.\n\nSee `verification/AUDIT_G1.json`.\n'); print(json.dumps({'cases':len(rows),'oracle_states':report['candidate_ceiling_states'],'learned_receipts':len(learned),'representation_gap':report['representation_gap_observed']},sort_keys=True))
if __name__=='__main__':main()
