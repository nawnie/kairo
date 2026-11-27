import argparse,json,subprocess,sys,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets'/'r68'; RESULTS=ROOT/'results'/'r68_valid'; POLICIES=('frontierpool_random','frontierpool_backprop','r0_frontierpool')
def cases():
 ops=['begin','left','right','merge','commit','inspect','reopen','close']; out=[]
 for i,(name,path) in enumerate((('fraud',['L']),('route',['R']),('policy',['L']))):
  bind={f'op_{j}':ops[(j+i*2)%8] for j in range(8)}; final={'node':'merged','pathway':path,'committed':True}
  out.append({'id':f'R68_{i+1}','baseline':{'node':'root','pathway':[],'committed':False},'draft':final,'final_expected':final,'expected_path':path,'bindings':bind,'goal':{'require':['path_verified','committed','graph_closed'],'forbid':[]}})
 return out
def main():
 a=argparse.ArgumentParser(); a.add_argument('command',choices=('prepare','run')); x=a.parse_args(); DATA.mkdir(parents=True,exist_ok=True)
 p=json.loads((ROOT/'datasets'/'r65'/'PROTOCOL.json').read_text()); p['policies']=list(POLICIES); p['challenge_queries']=1024; p['total_queries']=20000; p['total_symbols']=500000; p['state_cap']=256
 cs=cases(); (DATA/'PROTOCOL.json').write_text(json.dumps(p,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(cs,indent=2)+'\n'); files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n')
 if x.command=='prepare': print(json.dumps({'policies':POLICIES,'cases':3,'state_cap':256})); return
 for policy in POLICIES: subprocess.run([sys.executable,'-m','kairo_r68.benchmark','--policy',policy,'--output',str(RESULTS/policy),'--data-dir','datasets/r68'],cwd=ROOT,check=True)
if __name__=='__main__': main()
