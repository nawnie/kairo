import hashlib,json,tempfile
from pathlib import Path
from kairo_r11.reference import equivalence
from kairo_r24.backend import explore
from kairo_r68.backend import GraphWorkflow,inspect_artifact
ROOT=Path(__file__).resolve().parents[1]; RUN=ROOT/'results/r86/r86_compact_partition/R68_1'
def main():
 case=json.loads((ROOT/'datasets/r86/private_cases.json').read_text())[0]; s=json.loads((RUN/'SUMMARY.json').read_text()); r=json.loads((RUN/'RESULT.json').read_text()); b=json.loads((RUN/'BOUNDARY.json').read_text()); retained=json.loads((RUN/'RETAINED.json').read_text()); a=inspect_artifact(RUN/'ARTIFACTS/state.json',case)
 with tempfile.TemporaryDirectory(prefix='kairo_r86_audit_') as d: target=explore(GraphWorkflow(Path(d)/'evaluator',case),256)['model']
 learned=retained.get('model') if retained else None
 checks={'summary_consistent':s['queries']==25010 and s['acquisition_queries']==25000,'artifact_matches_expected':a['matches'],'independent_model_equivalence':equivalence(target,learned) if target and learned else None,'child_exitcode_zero':b['child_exitcode']==0,'private_files_copied':b['private_files_copied']==[],'query_budget_exhausted':r['base']['learning']['status']=='query_or_symbol_budget_exhausted','partition_attempt_or_budget_stop':any(e.get('type')=='compact_partition_refinement' for e in r['base']['learning']['events']) or r['base']['learning']['status']=='query_or_symbol_budget_exhausted','protocol_hash':hashlib.sha256((ROOT/'R86_PROTOCOL.md').read_bytes()).hexdigest()}
 report={'experiment':'R86-independent-audit','fixture':'R68_1','checks':checks,'artifact_sha256':a['sha256'],'learned_model_states':len(learned['transitions']) if learned else None,'goal_achieved':False}; (ROOT/'verification/R86_AUDIT.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps(report,indent=2,sort_keys=True))
if __name__=='__main__': main()
