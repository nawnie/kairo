from __future__ import annotations
import argparse,hashlib,json,random,subprocess
from pathlib import Path
from kairo_n2.experiment import observed_labels
ROOT=Path(__file__).resolve().parents[1]; SOURCE=ROOT/'datasets'/'r43'; DATA=ROOT/'datasets'/'r75'; RESULTS=ROOT/'results'/'r75c'; POLICIES=('targetpool_random','empirical_yield_pool','n2_yield_pool','n2_yield_shuffled')
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def fresh_cases():
    out=[]
    for i,c in enumerate(json.loads((SOURCE/'private_cases.json').read_text())):
        x=json.loads(json.dumps(c)); x['id']=f'N2_FRESH_{i+1}'; x['baseline']['service']=f'fresh_{i}'; x['draft']['service']=f'fresh_{i}'; x['final_expected']['service']=f'fresh_{i}'; x['baseline']['version']+=100; x['draft']['version']+=100; x['final_expected']['version']+=100
        names=list(x['bindings'].values()); names=names[i+1:]+names[:i+1]; x['bindings']={f'op_{j}':names[j] for j in range(8)}; out.append(x)
    return out
def pattern(word):
    names={}; out=[]
    for a in word:
        if a not in names: names[a]=len(names)
        out.append(str(names[a]))
    return ''.join(out)
def prepare():
    DATA.mkdir(parents=True,exist_ok=True); original_cases=json.loads((SOURCE/'private_cases.json').read_text()); cases=fresh_cases(); training=[]; witness_proof=json.loads((ROOT/'datasets'/'r63_live'/'R63_POOL_PROOF.json').read_text())
    for i,c in enumerate(original_cases): training += observed_labels(c,i)
    rates={}
    for word,label in training:
        key=pattern(word); rates.setdefault(key,[]).append(label)
    rates={k:sum(v)/len(v) for k,v in rates.items()}; pools={}
    for i,c in enumerate(cases):
        alphabet=sorted(c['bindings']); original=original_cases[i]; semantic=[original['bindings'][action] for action in witness_proof[f'D{i+1}']['witness']]; inverse={value:key for key,value in c['bindings'].items()}; witness=[inverse[value] for value in semantic]; rng=random.Random(7500+i); decoys=[]
        while len(decoys)<7:
            word=[rng.choice(alphabet) for _ in range(rng.randint(1,6))]
            if word!=witness and word not in decoys: decoys.append(word)
        pools[str(i)]=[{'word':witness,'kind':'fresh_reachable_witness'}]+[{'word':w,'kind':'fresh_decoy'} for w in decoys]
    protocol=json.loads((ROOT/'datasets'/'r63_live'/'PROTOCOL.json').read_text()); protocol.update({'policies':list(POLICIES),'candidate_pools':pools,'yield_training_rows':training,'empirical_pattern_rates':rates,'challenge_queries':8,'total_queries':12020,'total_symbols':240240})
    (DATA/'PROTOCOL.json').write_text(json.dumps(protocol,indent=2)+'\n'); (DATA/'private_cases.json').write_text(json.dumps(cases,indent=2)+'\n'); f={'files':{n:sha(DATA/n) for n in ('PROTOCOL.json','private_cases.json')},'protocol_sha256':sha(ROOT/'R24_PROTOCOL.md'),'sources':{'datasets/r23/PROTOCOL.json':sha(ROOT/'datasets/r23/PROTOCOL.json')},'goal_achieved':False}; (DATA/'FREEZE.json').write_text(json.dumps(f,indent=2)+'\n'); print(json.dumps({'cases':len(cases),'policies':POLICIES,'training_rows':len(training)},indent=2))
def run():
    for policy in POLICIES: subprocess.run(['py','-3.12','-m','kairo_r43.benchmark','--policy',policy,'--output',str(RESULTS/policy),'--data-dir','datasets/r75'],cwd=ROOT,check=True)
if __name__=='__main__':
    a=argparse.ArgumentParser(); a.add_argument('command',choices=('prepare','run')); x=a.parse_args(); prepare() if x.command=='prepare' else run()
