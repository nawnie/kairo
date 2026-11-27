import argparse
import copy
import json
from pathlib import Path
import random
from kairo_r11.benchmark import evaluate,write
from kairo_r11.reference import execute
from kairo_r12.benchmark import sha
from kairo_r12.transfer import select_seeds
from .benchmark import learn_in_process


def rename(cases,library,seed):
    symbols=set(a for case in cases for a in case['model']['alphabet'])
    symbols.update(a for donor in library['donors'] for a in donor['alphabet'])
    labels=[f'u{i:04d}' for i in range(len(symbols))];random.Random(seed).shuffle(labels)
    mapping=dict(zip(sorted(symbols),labels));renamed_cases=copy.deepcopy(cases);renamed_library=copy.deepcopy(library)
    for case in renamed_cases:
        model=case['model'];model['alphabet']=sorted(mapping[a] for a in model['alphabet'])
        model['transitions']={state:{mapping[a]:edge for a,edge in edges.items()}
                              for state,edges in model['transitions'].items()}
    for donor in renamed_library['donors']:
        donor['alphabet']=sorted(mapping[a] for a in donor['alphabet'])
        for field in ('access_words','distinguishing_suffixes'):
            donor[field]=[[mapping[a] for a in word] for word in donor[field]]
    rng=random.Random(seed+1000);checked=0
    for original,new in zip(cases,renamed_cases):
        for _ in range(100):
            word=tuple(rng.choice(original['model']['alphabet']) for _ in range(rng.randrange(65)))
            assert execute(original['model'],word)==execute(new['model'],tuple(mapping[a] for a in word))
            checked+=1
    return renamed_cases,renamed_library,mapping,checked


def run(root,output,seed):
    if seed not in (13101,13102,13103):raise ValueError('seed outside frozen supplemental protocol')
    data=root/'datasets/r13';frozen=json.loads((data/'FREEZE.json').read_text())
    assert all(sha(data/name)==digest for name,digest in frozen['files'].items())
    primary=root/'results/r13';before={p.relative_to(primary).as_posix():sha(p) for p in primary.rglob('*') if p.is_file()}
    cases=json.loads((data/'private_models.json').read_text());library=json.loads((data/'LIBRARY.json').read_text())
    cases,library,mapping,checked=rename(cases,library,seed)
    protocol=json.loads((data/'PROTOCOL.json').read_text());rows=[]
    write(output/'RENAME.json',{'mapping':mapping,'sampled_reference_traces_preserved':checked,
        'scope':'consistent input-label bijection; existing tasks, not fresh independent tasks'})
    for case in cases[1:]:
        for policy in ('cold','screened_learned','screened_random'):
            underlying='cold' if policy=='cold' else 'random_table' if policy=='screened_random' else 'learned_table'
            seeds=select_seeds(library,case['model']['alphabet'],underlying,seed+100)
            out=output/case['id']/policy;out.mkdir(parents=True,exist_ok=True)
            result,records,boundary=learn_in_process(case['model'],protocol,seeds,out,policy,frozen['screening_query_budget'])
            evaluation=evaluate(case['model'],result['model'],records,protocol)
            write(out/'SEEDS.json',seeds);write(out/'LEARNING.json',result)
            write(out/'BOUNDARY.json',boundary);write(out/'EVALUATION.json',evaluation)
            row={'case':case['id'],'policy':policy,'queries':result['queries'],'input_symbols':result['input_symbols'],
                'states':len(result['model']['transitions']) if result['model'] else 0,
                'learner_stop':result['status'],'exact_equivalent':evaluation['exact_equivalence']['equivalent'],
                'heldout_correct':evaluation['heldout_correct'],'heldout_words':evaluation['heldout_words'],
                'screening':result.get('screening')}
            rows.append(row);print(json.dumps({'seed':seed,**row}),flush=True)
    assert before=={p.relative_to(primary).as_posix():sha(p) for p in primary.rglob('*') if p.is_file()}
    write(output/'SUMMARY.json',{'goal_achieved':False,'seed':seed,'cases':rows,'primary_outputs_unchanged':True,
        'scope':'post-result robustness to consistent input renaming'})


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--seed',type=int,required=True)
    args=p.parse_args();run(Path.cwd(),args.output,args.seed)
