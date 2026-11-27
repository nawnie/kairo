import hashlib,json
from pathlib import Path
from kairo_r68.experiment import cases
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets/g3'
CONTROLS=('competent_replay_reacquisition','growth_disabled','updater_disabled','random_memory_matched','transformation_reuse_disabled')
CAUSES=('unknown_transformation','inadequate_updater','missing_representation_distinction','unstructured_negative_control')
def main():
    DATA.mkdir(parents=True,exist_ok=True); base=cases()
    public=[]; key=[]
    for i,cause in enumerate(CAUSES):
        src=base[i%len(base)].copy(); cid=f'G3_{i+1}'; variant=f'v{17+i*29}'; public.append({'id':cid,'variant_id':variant,'baseline':src['baseline'],'bindings':src['bindings'],'goal':src['goal'],'public_checkpoint':{'case_family':'R68-derived','control_set':list(CONTROLS)}}); key.append({'id':cid,'variant_id':variant,'cause':cause,'expected_diagnosis':cause,'perturbation':{'kind':('unknown_output_transformation' if cause=='unknown_transformation' else 'persistence_update_suppressed' if cause=='inadequate_updater' else 'observation_alias' if cause=='missing_representation_distinction' else 'none'),'parameters':{}},'final_expected':src['final_expected'],'expected_path':src['expected_path']})
    protocol={'schema':'kairo.g3.blinded.v1','cases':[x['id'] for x in public],'controls':list(CONTROLS),'causes':list(CAUSES),'learner_may_read':('public_cases.json','PROTOCOL.json'),'learner_may_not_read':('CAUSE_KEY.private.json','AUDIT_G3.json'),'outcomes_required':['artifact_correctness','exact_behavior','repair_cost','unnecessary_growth','diagnosis'],'goal_achieved':False}
    (DATA/'public_cases.json').write_text(json.dumps(public,indent=2)+'\n'); (DATA/'CAUSE_KEY.private.json').write_text(json.dumps(key,indent=2)+'\n'); (DATA/'PROTOCOL.json').write_text(json.dumps(protocol,indent=2)+'\n')
    files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('public_cases.json','CAUSE_KEY.private.json','PROTOCOL.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'schema':'kairo.g3.freeze.v1','files':files,'protocol_sha256':hashlib.sha256((ROOT/'G3_PROTOCOL.md').read_bytes()).hexdigest(),'goal_achieved':False},indent=2)+'\n'); print(json.dumps({'cases':len(public),'controls':len(CONTROLS),'frozen':True,'outcomes_run':False},sort_keys=True))
if __name__=='__main__':main()
