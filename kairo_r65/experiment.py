import argparse,json,subprocess,sys,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets'/'r65'; RESULTS=ROOT/'results'/'r65'; POLICIES=('frontierpool_random','frontierpool_backprop','r0_frontierpool')
def prepare():
 DATA.mkdir(parents=True,exist_ok=True); p=json.loads((ROOT/'datasets'/'r64'/'PROTOCOL.json').read_text()); p['policies']=list(POLICIES); p['challenge_queries']=1024; (DATA/'PROTOCOL.json').write_text(json.dumps(p,indent=2)+'\n'); (DATA/'private_cases.json').write_text((ROOT/'datasets'/'r64'/'private_cases.json').read_text()); files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n')
def main():
 parser=argparse.ArgumentParser(); parser.add_argument('command',choices=('prepare','run')); a=parser.parse_args(); prepare()
 if a.command=='prepare': print(json.dumps({'policies':POLICIES,'challenge_queries':1024})); return
 for p in POLICIES: subprocess.run([sys.executable,'-m','kairo_r43.benchmark','--policy',p,'--output',str(RESULTS/p),'--data-dir','datasets/r65'],cwd=ROOT,check=True)
if __name__=='__main__': main()
