import hashlib,json,subprocess,sys
from pathlib import Path
from kairo_r68.experiment import cases
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets/r89'; RESULTS=ROOT/'results/r89'; POLICY='targetpool_r89_repair_trigger'
def prepare():
    DATA.mkdir(parents=True,exist_ok=True)
    p=json.loads((ROOT/'datasets/r82/PROTOCOL.json').read_text()); p['policies']=[POLICY]
    p['candidate_pools']={'0':[{'word':['op_1','op_4','op_6','op_5'],'kind':'predeclared_negative_control','control_id':'R89-C1'}]}
    p['challenge_queries']=1; p['learning'].update({'representative_cap':64,'middle_depth':4,'max_middle_depth':4,'round_budget':60})
    (DATA/'PROTOCOL.json').write_text(json.dumps(p,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(cases()[:1],indent=2)+'\n')
    files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}
    (DATA/'FREEZE.json').write_text(json.dumps({'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n')
if __name__=='__main__':
    prepare(); RESULTS.mkdir(parents=True,exist_ok=True); subprocess.run([sys.executable,'-m','kairo_r79.benchmark','--policy',POLICY,'--output',str(RESULTS/POLICY),'--data-dir','datasets/r89'],cwd=ROOT,check=True)
