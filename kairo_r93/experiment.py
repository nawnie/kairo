import hashlib,json,subprocess,sys
from pathlib import Path
from kairo_r68.experiment import cases
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets/r93'; RESULTS=ROOT/'results/r93'; POLICY='targetpool_r93_multi_witness'
def prepare():
    DATA.mkdir(parents=True,exist_ok=True); p=json.loads((ROOT/'datasets/r92/PROTOCOL.json').read_text()); p['policies']=[POLICY]
    p['candidate_pools']={'0':[{'word':['op_7','op_0'],'kind':'predeclared_negative_control','control_id':'R93-C1'},{'word':['op_1','op_1','op_3'],'kind':'predeclared_negative_control','control_id':'R93-C2'},{'word':['op_2','op_1','op_5'],'kind':'predeclared_negative_control','control_id':'R93-C3'}]}
    p['challenge_queries']=3; p['learning'].update({'distinguishing_row_operation':True,'corrective_row_priority':True,'merge_representative_cap':16,'round_budget':12,'middle_depth':2,'max_middle_depth':2})
    (DATA/'PROTOCOL.json').write_text(json.dumps(p,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(cases()[:1],indent=2)+'\n')
    files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n')
if __name__=='__main__':
    prepare(); RESULTS.mkdir(parents=True,exist_ok=True); subprocess.run([sys.executable,'-m','kairo_r79.benchmark','--policy',POLICY,'--output',str(RESULTS/POLICY),'--data-dir','datasets/r93'],cwd=ROOT,check=True)
