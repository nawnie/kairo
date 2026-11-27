import hashlib,json,subprocess,sys
from pathlib import Path
from kairo_r68.experiment import cases
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets/r92'; RESULTS=ROOT/'results/r92'; POLICY='targetpool_r92_corrective_row'
def prepare():
    DATA.mkdir(parents=True,exist_ok=True); p=json.loads((ROOT/'datasets/r91/PROTOCOL.json').read_text()); p['policies']=[POLICY]
    p['candidate_pools']={'0':[{'word':['op_2','op_1','op_5'],'kind':'predeclared_negative_control','control_id':'R92-C1'}]}; p['challenge_queries']=1
    p['learning'].update({'distinguishing_row_operation':True,'corrective_row_priority':True,'merge_representative_cap':16,'round_budget':12,'middle_depth':2,'max_middle_depth':2})
    (DATA/'PROTOCOL.json').write_text(json.dumps(p,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(cases()[:1],indent=2)+'\n')
    files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n')
if __name__=='__main__':
    prepare(); RESULTS.mkdir(parents=True,exist_ok=True); subprocess.run([sys.executable,'-m','kairo_r79.benchmark','--policy',POLICY,'--output',str(RESULTS/POLICY),'--data-dir','datasets/r92'],cwd=ROOT,check=True)
