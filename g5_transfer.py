import json,tempfile
from pathlib import Path
from kairo_r68.experiment import cases
from kairo_r68.backend import GraphWorkflow
ROOT=Path(__file__).resolve().parent
def semantic_plan(case):
    inv={v:k for k,v in case['bindings'].items()}; side=inv['left' if case['expected_path']==['L'] else 'right']; return [inv['begin'],side,side,inv['merge'],inv['inspect'],inv['commit'],inv['close']]
def main():
    original=cases()[0]; perm={'op_0':'op_3','op_1':'op_7','op_2':'op_0','op_3':'op_6','op_4':'op_2','op_5':'op_4','op_6':'op_1','op_7':'op_5'}; twin={**original,'id':'G5_TWIN','bindings':{perm[k]:v for k,v in original['bindings'].items()}}
    with tempfile.TemporaryDirectory(prefix='kairo_g5_twin_') as d:
        a=GraphWorkflow(Path(d)/'a',original); ao=[a.step(x) for x in semantic_plan(original)]; a_state=a.persisted(); b=GraphWorkflow(Path(d)/'b',twin); bo=[b.step(x) for x in semantic_plan(twin)]; b_state=b.persisted()
    report={'schema':'kairo.g5.transfer.v1','original_outputs':ao,'twin_outputs':bo,'normalized_equivalent':ao==bo,'original_artifact':a_state,'twin_artifact':b_state,'goal_achieved':False}; (ROOT/'verification/AUDIT_G5_TRANSFER.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({'normalized_equivalent':report['normalized_equivalent'],'original_steps':len(ao),'twin_steps':len(bo)},sort_keys=True))
if __name__=='__main__':main()
