import json,tempfile
from pathlib import Path
from kairo_r68.experiment import cases
from kairo_r68.backend import inspect_artifact
ROOT=Path(__file__).resolve().parent
def main():
    case=cases()[0]; source=ROOT/'results/r90/targetpool_r90_metered_merge/R68_1/ARTIFACTS/state.json'
    with tempfile.TemporaryDirectory(prefix='kairo_g5_') as d:
        clean=Path(d)/'clean.json'; clean.write_bytes(source.read_bytes()); clean_check=inspect_artifact(clean,case)
        value=json.loads(source.read_text()); value['committed']=not value.get('committed',False); mutated=Path(d)/'mutated.json'; mutated.write_text(json.dumps(value,sort_keys=True,indent=2)+'\n'); mutation_check=inspect_artifact(mutated,case)
    report={'schema':'kairo.g5.attack.v1','fresh_process_replay':clean_check,'mutation_attack':mutation_check,'checks':{'clean_artifact_reader_passes':clean_check['matches'],'mutation_detected':not mutation_check['matches'],'no_runtime_claim':True},'independent_attack_complete':clean_check['matches'] and not mutation_check['matches'],'goal_achieved':False}; (ROOT/'verification/AUDIT_G5.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps(report['checks'],sort_keys=True))
if __name__=='__main__':main()
