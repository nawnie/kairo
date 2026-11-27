import hashlib,json,subprocess,sys
from pathlib import Path
from kairo_r68.experiment import cases
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets/r87'; RESULTS=ROOT/'results/r87'; POLICY='r87_bounded_representatives'
def prepare():
 DATA.mkdir(parents=True,exist_ok=True); p=json.loads((ROOT/'datasets/r82/PROTOCOL.json').read_text()); p['policies']=[POLICY]; p['learning'].update({'representative_cap':64,'partition_rounds':8,'middle_depth':4,'max_middle_depth':4})
 (DATA/'PROTOCOL.json').write_text(json.dumps(p,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(cases()[:1],indent=2)+'\n'); files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n')
if __name__=='__main__':
 prepare(); RESULTS.mkdir(parents=True,exist_ok=True); subprocess.run([sys.executable,'-m','kairo_r79.benchmark','--policy',POLICY,'--output',str(RESULTS/POLICY),'--data-dir','datasets/r87'],cwd=ROOT,check=True)
