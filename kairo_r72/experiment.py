from __future__ import annotations
import argparse, hashlib, json, subprocess
from pathlib import Path
from kairo_r68.experiment import cases

ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets'/'r72'; RESULTS=ROOT/'results'/'r72'; POLICIES=('frontierpool_random','frontierpool_backprop','r0_frontierpool')
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def prepare():
    DATA.mkdir(parents=True,exist_ok=True); source=json.loads((ROOT/'datasets'/'r65'/'PROTOCOL.json').read_text()); source['policies']=list(POLICIES); source['challenge_queries']=32; source['total_queries']=100000; source['total_symbols']=2000000; source['state_cap']=256; source['learning']['middle_depth']=2; source['learning']['max_middle_depth']=2
    (DATA/'PROTOCOL.json').write_text(json.dumps(source,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(cases(),indent=2)+'\n'); f={'files':{n:sha(DATA/n) for n in ('PROTOCOL.json','private_cases.json')},'protocol_sha256':sha(ROOT/'R24_PROTOCOL.md'),'sources':{},'goal_achieved':False}; (DATA/'FREEZE.json').write_text(json.dumps(f,indent=2)+'\n'); print(json.dumps({'cases':len(cases()),'policies':POLICIES,'challenge_queries':32,'total_queries':100000},indent=2))
def run():
    for policy in POLICIES: subprocess.run(['py','-3.12','-m','kairo_r68.benchmark','--policy',policy,'--output',str(RESULTS/policy),'--data-dir','datasets/r72'],cwd=ROOT,check=True)
if __name__=='__main__':
    a=argparse.ArgumentParser(); a.add_argument('command',choices=('prepare','run')); x=a.parse_args(); prepare() if x.command=='prepare' else run()
