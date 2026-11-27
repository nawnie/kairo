import argparse,json,subprocess,sys,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets'/'r67'; RESULTS=ROOT/'results'/'r67'; POLICIES=('frontierpool_random','frontierpool_backprop','r0_frontierpool')
OPS=['start','stage','check','audit','release','refresh','revert','stop']
def cases():
 out=[]
 for i,(name,base,final) in enumerate((
  ('etl',{'pipeline':'etl','revision':2,'enabled':False,'steps':['extract','load']},{'pipeline':'etl','revision':3,'enabled':True,'steps':['extract','transform','load']}),
  ('notify',{'pipeline':'notify','revision':8,'enabled':True,'steps':['queue','send']},{'pipeline':'notify','revision':9,'enabled':True,'steps':['queue','filter','send']}),
  ('index',{'pipeline':'index','revision':5,'enabled':False,'steps':['scan','merge']},{'pipeline':'index','revision':6,'enabled':True,'steps':['scan','rank','merge']}))):
  b={f'op_{j}':OPS[(j+i*3)%len(OPS)] for j in range(8)}
  out.append({'id':f'R67_{i+1}','baseline':base,'draft':final,'final_expected':final,'bindings':b,'goal':{'require':['staged_audited','check_passed','released_audited','pipeline_stopped'],'forbid':[]}})
 return out
def prepare():
 DATA.mkdir(parents=True,exist_ok=True); p=json.loads((ROOT/'datasets'/'r65'/'PROTOCOL.json').read_text()); p['policies']=list(POLICIES); p['challenge_queries']=1024; cs=cases()
 (DATA/'PROTOCOL.json').write_text(json.dumps(p,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(cs,indent=2)+'\n'); files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n')
def main():
 a=argparse.ArgumentParser(); a.add_argument('command',choices=('prepare','run')); x=a.parse_args(); prepare()
 if x.command=='prepare': print(json.dumps({'policies':POLICIES,'cases':3})); return
 for p in POLICIES: subprocess.run([sys.executable,'-m','kairo_r67.benchmark','--policy',p,'--output',str(RESULTS/p),'--data-dir','datasets/r67'],cwd=ROOT,check=True)
if __name__=='__main__': main()
