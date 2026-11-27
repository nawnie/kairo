import argparse, hashlib, json, subprocess, sys
from pathlib import Path
from kairo_r43.experiment import cases as source_cases
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets'/'r62'; RESULTS=ROOT/'results'/'r62'
POLICIES=('frontierpool_random','frontierpool_backprop','frontierpool_structured')
def prepare():
    DATA.mkdir(parents=True,exist_ok=True); protocol=json.loads((ROOT/'datasets'/'r59'/'PROTOCOL.json').read_text()); protocol['policies']=list(POLICIES); protocol['challenge_queries']=128
    fresh=[]
    for index,case in enumerate(source_cases()):
        value=json.loads(json.dumps(case)); value['id']=f"R62_{index+1}"
        names=list(value['bindings'].values()); shift=(index+3)%len(names); rotated=names[shift:]+names[:shift]; value['bindings']={f'op_{i}':rotated[i] for i in range(len(rotated))}; value['baseline']['version']+=10; value['draft']['version']+=10; value['final_expected']['version']+=10; fresh.append(value)
    (DATA/'PROTOCOL.json').write_text(json.dumps(protocol,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(fresh,indent=2)+'\n'); files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; (DATA/'FREEZE.json').write_text(json.dumps({'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False},indent=2)+'\n'); return fresh
def main():
    parser=argparse.ArgumentParser(); parser.add_argument('command',choices=('prepare','run')); args=parser.parse_args(); prepare()
    if args.command=='prepare': print(json.dumps({'policies':POLICIES,'cases':len(source_cases())})); return
    for policy in POLICIES: subprocess.run([sys.executable,'-m','kairo_r43.benchmark','--policy',policy,'--output',str(RESULTS/policy),'--data-dir','datasets/r62'],cwd=ROOT,check=True)
if __name__=='__main__': main()
