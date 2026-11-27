"""Fresh-process saved-model restore and physical screening-account audit."""
import argparse
import json
from pathlib import Path
from kairo_r11.model import Model
from kairo_r11.reference import equivalence,execute
from .robustness import rename


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    root=Path.cwd();cases=json.loads((root/'datasets/r13/private_models.json').read_text())
    library=json.loads((root/'datasets/r13/LIBRARY.json').read_text());rows=[];screened=0
    branches=[('r13',cases)]
    for seed in (13101,13102,13103):
        changed,_,mapping,_=rename(cases,library,seed)
        branch=f'r13_robustness/seed_{seed}'
        assert json.loads((root/'results'/branch/'RENAME.json').read_text())['mapping']==mapping
        branches.append((branch,changed))
    for branch,worlds in branches:
        targets={case['id']:case['model'] for case in worlds}
        for path in sorted((root/'results'/branch).rglob('LEARNING.json')):
            case=path.relative_to(root/'results'/branch).parts[0];target=targets[case]
            value=json.loads(path.read_text());saved=value['model']
            evaluation=json.loads((path.parent/'EVALUATION.json').read_text())
            model=Model.from_dict(saved);assert model.to_dict()==saved
            actual=equivalence(target,model.to_dict())
            assert json.loads(json.dumps(actual))==evaluation['exact_equivalence']
            screen=value.get('screening');physical=0;symbols=0
            if screen is not None:
                screened+=1
                records=[json.loads(line) for line in (path.parent/'QUERY_LOG.jsonl').read_text().splitlines()]
                assert len(records)==value['queries']
                assert sum(len(record['word']) for record in records)==value['input_symbols']
                observed={():()}
                for record in records:
                    word=tuple(record['word']);output=tuple(record['output'])
                    assert output==execute(target,word)
                    for n in range(len(word)+1):
                        assert word[:n] not in observed or observed[word[:n]]==output[:n]
                        observed[word[:n]]=output[:n]
                last_index=0;accepts=0
                for event in value['events']:
                    if event['type']=='screening_pass':
                        left,right=event['query_index_before'],event['query_index_after']
                        assert last_index<=left<=right<=len(records);last_index=right
                        part=records[left:right]
                        assert len(part)==event['queries']
                        assert sum(len(r['word']) for r in part)==event['input_symbols']
                        physical+=len(part);symbols+=event['input_symbols']
                    elif event['type']=='screening_counterexample':
                        word=tuple(event['word']);assert observed[word]==tuple(event['observed'])
                        assert event['observed']!=event['predicted'];accepts+=1
                assert physical==screen['queries']<=screen['query_quota']
                assert symbols==screen['input_symbols']
                assert accepts==screen['accepted_counterexamples']
            rows.append({'path':path.relative_to(root).as_posix(),'exact_equivalent':actual['equivalent'],
                         'physical_screening_queries_verified':physical,'screening_symbols_verified':symbols})
    args.output.write_text(json.dumps({'passed':True,'restored_models':len(rows),'screened_runs_audited':screened,
        'screening_observations_recomputed_from_reference':True,'rows':rows},indent=2)+'\n')


if __name__=='__main__':main()
