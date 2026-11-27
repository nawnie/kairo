import hashlib,json,subprocess,sys
from pathlib import Path
from kairo_r68.experiment import cases
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets/g2'; RESULTS=ROOT/'results/g2'; POLICIES=('targetpool_lane_a','targetpool_lane_b','targetpool_lane_c','targetpool_lane_d','targetpool_lane_e')
def main():
    DATA.mkdir(parents=True,exist_ok=True); p=json.loads((ROOT/'datasets/r68/PROTOCOL.json').read_text()); p['policies']=list(POLICIES); p['challenge_queries']=128; p['candidate_pools']={'0':[{'word':w,'kind':'g2_shared_pool'} for w in json.loads((ROOT/'verification/AUDIT_G2_POOL.json').read_text())['pool']['128']]}; p['total_queries']=20000; p['total_symbols']=500000
    (DATA/'PROTOCOL.json').write_text(json.dumps(p,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(cases()[:1],indent=2)+'\n'); files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'schema':'kairo.g2.freeze.v1','files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n')
    RESULTS.mkdir(parents=True,exist_ok=True)
    for policy in POLICIES: subprocess.run([sys.executable,'-m','kairo_r79.benchmark','--policy',policy,'--output',str(RESULTS/policy),'--data-dir','datasets/g2'],cwd=ROOT,check=True)
if __name__=='__main__':main()
