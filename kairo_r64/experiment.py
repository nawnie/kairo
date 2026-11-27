import argparse,json,subprocess,sys,hashlib
from pathlib import Path
from kairo_r43.experiment import cases as source_cases
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets'/'r64'; RESULTS=ROOT/'results'/'r64'; POLICIES=('frontierpool_random','frontierpool_backprop','r0_frontierpool')
def prepare():
 DATA.mkdir(parents=True,exist_ok=True); p=json.loads((ROOT/'datasets'/'r63'/'PROTOCOL.json').read_text()); p['policies']=list(POLICIES); p['challenge_queries']=4168
 fresh=[]
 for i,c in enumerate(source_cases()):
  v=json.loads(json.dumps(c)); v['id']=f'R64_{i+1}'; names=list(v['bindings'].values()); shift=(i+6)%len(names); names=names[shift:]+names[:shift]; v['bindings']={f'op_{j}':names[j] for j in range(len(names))}; v['baseline']['version']+=30; v['draft']['version']+=30; v['final_expected']['version']+=30; fresh.append(v)
 (DATA/'PROTOCOL.json').write_text(json.dumps(p,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(fresh,indent=2)+'\n'); files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n')
def main():
 parser=argparse.ArgumentParser(); parser.add_argument('command',choices=('prepare','run')); a=parser.parse_args(); prepare()
 if a.command=='prepare': print(json.dumps({'policies':POLICIES})); return
 for p in POLICIES: subprocess.run([sys.executable,'-m','kairo_r43.benchmark','--policy',p,'--output',str(RESULTS/p),'--data-dir','datasets/r64'],cwd=ROOT,check=True)
if __name__=='__main__': main()
