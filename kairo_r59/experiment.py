import argparse, hashlib, json, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'datasets'/'r59'; RESULTS=ROOT/'results'/'r59'
def prepare():
    source=ROOT/'datasets'/'r58'; DATA.mkdir(parents=True,exist_ok=True); protocol=json.loads((source/'PROTOCOL.json').read_text()); protocol['challenge_queries']=4168; protocol['policies']=['frontierpool_random','frontierpool_backprop','frontierpool_structured']; (DATA/'PROTOCOL.json').write_text(json.dumps(protocol,indent=2)+'\n'); (DATA/'private_cases.json').write_text((source/'private_cases.json').read_text()); files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ('PROTOCOL.json','private_cases.json')}; freeze={'files':files,'protocol_sha256':hashlib.sha256((ROOT/'R24_PROTOCOL.md').read_bytes()).hexdigest(),'sources':{},'goal_achieved':False}; (DATA/'FREEZE.json').write_text(json.dumps(freeze,indent=2)+'\n'); return protocol['policies']
def main():
    parser=argparse.ArgumentParser(); parser.add_argument('command',choices=('prepare','run')); args=parser.parse_args(); policies=prepare()
    if args.command=='prepare': print(json.dumps({'policies':policies})); return
    for policy in policies: subprocess.run([sys.executable,'-m','kairo_r43.benchmark','--policy',policy,'--output',str(RESULTS/policy),'--data-dir','datasets/r59'],cwd=ROOT,check=True)
if __name__=='__main__': main()
