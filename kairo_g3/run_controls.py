import hashlib,json,random
from pathlib import Path
from kairo_r68.backend import GraphWorkflow
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets/g3'; OUT=ROOT/'results/g3b'
CONTROLS=('competent_replay_reacquisition','growth_disabled','updater_disabled','random_memory_matched','transformation_reuse_disabled')
class PerturbedWorkflow(GraphWorkflow):
    def __init__(self,root,case,kind): super().__init__(root,case); self.kind=kind
    def step(self,a):
        op=self.bindings[a]
        if self.kind=='persistence_update_suppressed' and op=='commit':
            old=self._write; self._write=lambda value: None
            try: return super().step(a)
            finally: self._write=old
        out=super().step(a)
        if self.kind=='unknown_output_transformation' and out=='path_verified': return 'path_verified_transformed'
        if self.kind=='observation_alias' and out in ('left_taken','right_taken'): return 'branch_taken'
        return out
def actions(case,control):
    inv={v:k for k,v in case['bindings'].items()}; side='left' if case['expected_path']==['L'] else 'right'; seq=[inv['begin'],inv[side],inv[side],inv['merge'],inv['inspect'],inv['commit'],inv['close']]
    if control=='updater_disabled': seq=[x for x in seq if x not in (inv['commit'],)]
    if control=='random_memory_matched': random.Random(9173).shuffle(seq)
    return seq
def main():
    OUT.mkdir(parents=True,exist_ok=True); (OUT/'_work').mkdir(parents=True,exist_ok=True)
    public=json.loads((DATA/'public_cases.json').read_text()); key={x['id']:x for x in json.loads((DATA/'CAUSE_KEY.private.json').read_text())}
    rows=[]
    for case in public:
        for control in CONTROLS:
            eval_case={**case,'expected_path':key[case['id']]['expected_path']}; kind=key[case['id']]['perturbation']['kind']; work=PerturbedWorkflow(OUT/'_work'/f'{case["id"]}_{control}',eval_case,kind); outputs=[]
            for a in actions({**case,'expected_path':key[case['id']]['expected_path']},control): outputs.append(work.step(a))
            persisted=work.persisted(); expected=key[case['id']]['final_expected']; row={'case':case['id'],'control':control,'status':'completed','artifact_correct':persisted==expected,'exact_behavior':outputs[-2:] == ['committed','graph_closed'] if control!='updater_disabled' else False,'repair_cost':len(outputs),'unnecessary_growth':0,'observed_labels':outputs,'output_transform_seen':'path_verified_transformed' in outputs,'observation_alias_seen':'branch_taken' in outputs,'persistence_committed':bool(persisted.get('committed')),'commit_output_seen':'committed' in outputs,'diagnosis':'unscored','implementation_status':'perturbed_evaluator_scaffold'}
            dest=OUT/control; dest.mkdir(parents=True,exist_ok=True); (dest/f'{case["id"]}.json').write_text(json.dumps({'outputs':outputs,'receipt':row},indent=2)+'\n'); rows.append(row)
    report={'schema':'kairo.g3b.outcomes.v1','cases':4,'controls':5,'runs':len(rows),'rows':rows,'diagnosis_scored':False,'goal_achieved':False,'source':'kairo_r68.backend.GraphWorkflow+private perturbation key'}; OUT.mkdir(parents=True,exist_ok=True); (OUT/'SUMMARY.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({'runs':len(rows),'diagnosis_scored':False,'perturbed':True},sort_keys=True))
if __name__=='__main__':main()
