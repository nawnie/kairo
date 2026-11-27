import argparse,json,subprocess,sys,hashlib
from pathlib import Path
from kairo_r43.experiment import cases as source_cases
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets'/'r66'; RESULTS=ROOT/'results'/'r66'; POLICIES=('frontierpool_random','frontierpool_backprop','r0_frontierpool')
def prepare():
 DATA.mkdir(parents=True,exist_ok=True); p=json.loads((ROOT/'datasets'/'r65'/'PROTOCOL.json').read_text()); p['policies']=list(POLICIES); p['challenge_queries']=1024; fresh=[]
 for batch,shift_base in enumerate((7,2)):
  for i,c in enumerate(source_cases()):
   v=json.loads(json.dumps(c)); v['id']=f'R66_{batch+1}_{i+1}'; names=list(v['bindings'].values()); shift=(i+shift_base)%len(names); names=names[shift:]+names[:shift]; v['bindings']={f'op_{j}':names[j] for j in range(len(names))}; bump=40+batch*10; v['baseline']['version']+=bump; v['draft']['version']+=bump; v['final_expected']['version']+=bump; v['baseline']['service']=f"svc_{batch}_{i}"; v['draft']['service']=f"svc_{batch}_{i}"; v['final_expected']['service']=f"svc_{batch}_{i}"; fresh.append(v)
 (DATA/'PROTOCOL.json').write_text(json.dumps(p,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(fresh,indent=2)+'\n'); files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n')
def main():
 parser=argparse.ArgumentParser(); parser.add_argument('command',choices=('prepare','run')); a=parser.parse_args(); prepare()
 if a.command=='prepare': print(json.dumps({'policies':POLICIES,'cases':6})); return
 for p in POLICIES: subprocess.run([sys.executable,'-m','kairo_r43.benchmark','--policy',p,'--output',str(RESULTS/p),'--data-dir','datasets/r66'],cwd=ROOT,check=True)
if __name__=='__main__': main()
