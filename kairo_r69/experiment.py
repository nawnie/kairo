import argparse,json,subprocess,sys,hashlib
from pathlib import Path
from kairo_r68.experiment import cases
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets'/'r69'; RESULTS=ROOT/'results'/'r69_fix'; POLICIES=('frontierpool_random','graph_short_path','r0_frontierpool')
def main():
 a=argparse.ArgumentParser(); a.add_argument('command',choices=('prepare','run')); x=a.parse_args(); DATA.mkdir(parents=True,exist_ok=True); p=json.loads((ROOT/'datasets'/'r68'/'PROTOCOL.json').read_text()); p['policies']=list(POLICIES); p['challenge_queries']=1024; p['total_queries']=20000; p['total_symbols']=500000; p['state_cap']=256; cs=cases(); (DATA/'PROTOCOL.json').write_text(json.dumps(p,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(cs,indent=2)+'\n'); files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n');
 if x.command=='prepare': print(json.dumps({'policies':POLICIES,'cases':3})); return
 for policy in POLICIES: subprocess.run([sys.executable,'-m','kairo_r69.benchmark','--policy',policy,'--output',str(RESULTS/policy),'--data-dir','datasets/r69'],cwd=ROOT,check=True)
if __name__=='__main__': main()
