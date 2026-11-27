import hashlib,json,tempfile
from pathlib import Path
from kairo_r11.reference import equivalence
from kairo_r24.backend import explore
from kairo_r68.backend import GraphWorkflow,inspect_artifact
ROOT=Path(__file__).resolve().parents[1]; RUN=ROOT/'results/r93/targetpool_r93_multi_witness/R68_1'
def main():
    case=json.loads((ROOT/'datasets/r93/private_cases.json').read_text())[0]; s=json.loads((RUN/'SUMMARY.json').read_text()); result=json.loads((RUN/'RESULT.json').read_text()); b=json.loads((RUN/'BOUNDARY.json').read_text()); retained=json.loads((RUN/'RETAINED.json').read_text()); artifact=inspect_artifact(RUN/'ARTIFACTS/state.json',case); repair=result['repair']; events=repair.get('events',[])
    with tempfile.TemporaryDirectory(prefix='kairo_r93_audit_') as d: target=explore(GraphWorkflow(Path(d)/'evaluator',case),256)['model']
    learned=repair.get('model') or retained.get('model')
    checks={'summary_consistent':s['queries']==540 and s['acquisition_queries']==536 and s['challenge_queries']==2 and s['validation_queries']==2,'artifact_matches_expected':artifact['matches'],'independent_model_equivalence':equivalence(target,learned) if learned else None,'child_exitcode_zero':b['child_exitcode']==0,'private_files_copied':b['private_files_copied']==[],'merge_event_present':any(e.get('type')=='incremental_representative_merge' for e in events),'distinguishing_row_event_present':any(e.get('type')=='distinguishing_row_operation' for e in events),'repeated_counterexample_present':len([e for e in events if e.get('type')=='merged_counterexample'])>=2,'validation_rejected':result['repair_validation']['accepted'] is False,'protocol_hash':hashlib.sha256((ROOT/'R93_PROTOCOL.md').read_bytes()).hexdigest()}
    report={'experiment':'R93-independent-audit','fixture':'R68_1','checks':checks,'artifact_sha256':artifact['sha256'],'learned_model_states':len(learned['transitions']) if learned else None,'goal_achieved':False}; (ROOT/'verification/R93_AUDIT.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps(report,indent=2,sort_keys=True))
if __name__=='__main__':main()
