import hashlib,json,tempfile
from pathlib import Path
from kairo_r11.reference import equivalence
from kairo_r24.backend import explore
from kairo_r68.backend import GraphWorkflow,inspect_artifact

ROOT=Path(__file__).resolve().parents[1]
RUN=ROOT/'results/r88/r88_incremental_merge/R68_1'

def main():
    case=json.loads((ROOT/'datasets/r88/private_cases.json').read_text())[0]
    summary=json.loads((RUN/'SUMMARY.json').read_text())
    result=json.loads((RUN/'RESULT.json').read_text())
    boundary=json.loads((RUN/'BOUNDARY.json').read_text())
    retained=json.loads((RUN/'RETAINED.json').read_text())
    artifact=inspect_artifact(RUN/'ARTIFACTS/state.json',case)
    with tempfile.TemporaryDirectory(prefix='kairo_r88_audit_') as d:
        target=explore(GraphWorkflow(Path(d)/'evaluator',case),256)['model']
    learned=retained.get('model') if retained else None
    learning=result['base']['learning']
    events=learning.get('events',[])
    checks={
        'summary_consistent': summary['queries']==25010 and summary['acquisition_queries']==25000,
        'artifact_matches_expected': artifact['matches'],
        'independent_model_equivalence': equivalence(target,learned) if target and learned else None,
        'child_exitcode_zero': boundary['child_exitcode']==0,
        'private_files_copied': boundary['private_files_copied']==[],
        'query_budget_exhausted': learning['status']=='query_or_symbol_budget_exhausted',
        'incremental_merge_event_present': any(e.get('type')=='incremental_representative_merge' for e in events),
        'counterexample_event_present': any(e.get('type')=='merged_counterexample' for e in events),
        'protocol_hash': hashlib.sha256((ROOT/'R88_PROTOCOL.md').read_bytes()).hexdigest(),
    }
    report={'experiment':'R88-independent-audit','fixture':'R68_1','checks':checks,
            'artifact_sha256':artifact['sha256'],
            'learned_model_states':len(learned['transitions']) if learned else None,
            'goal_achieved':False}
    (ROOT/'verification/R88_AUDIT.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2,sort_keys=True))

if __name__=='__main__': main()
