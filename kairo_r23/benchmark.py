import argparse
import json
from pathlib import Path
import tempfile
from kairo_r11.benchmark import write
from kairo_r11.reference import equivalence
from kairo_r12.benchmark import sha
from kairo_r22.file_backend import FileTools,explore
from .host import Host
from .process import child


def frozen(root):
    data=root/'datasets/r23';load=lambda n:json.loads((data/n).read_text());f=load('FREEZE.json')
    assert all(sha(data/n)==v for n,v in f['files'].items()) and sha(root/'R23_PROTOCOL.md')==f['protocol_sha256']
    assert all(sha(root/n)==v for n,v in f['sources'].items())
    return data,load


def run(root,out,policy):
    data,load=frozen(root);protocol=load('PROTOCOL.json');assert policy in protocol['policies']
    artifact=load('INITIAL_LEARNING.json');rows=[]
    for ordinal,case in enumerate(load('private_cases.json')):
        dest=out/case['id'];boot={'policy':policy,'protocol':protocol,'alphabet':sorted(case['bindings']),
            'ordinal':ordinal,'goal':{'require':['report_verified'],'forbid':[]},'retained':artifact}
        with tempfile.TemporaryDirectory(prefix='kairo_r23_files_') as directory:
            make=lambda name:FileTools(Path(directory)/name,data/case['source'],data/case['expected'],case['bindings'])
            host=Host(make('probe'),make('actual'),protocol)
            result=child(root,dest,boot,host,'kairo_r23.client')
            assert result['queries']==host.queries and result['input_symbols']==host.symbols and not host.acquiring
            snapshot=host.actual.snapshot();assert snapshot==host.checkpoint
            artifacts=dest/'ARTIFACTS';artifacts.mkdir()
            for name,value in snapshot.items():(artifacts/name).write_bytes(bytes.fromhex(value))
            matches='report.csv' in snapshot and bytes.fromhex(snapshot['report.csv'])==(data/case['expected']).read_bytes()
            assert (result['status']=='success')==matches
            evaluation=explore(make('evaluator'),protocol['state_cap']);target=evaluation['model']
            def compare(value):return equivalence(target,value['model']) if target and value and value['model'] else None
            evaluation.update(incoming_equivalence=compare(artifact),before_challenges_equivalence=compare(result['base']['retained']),
                final_equivalence=compare(result['retained']),artifact_bytes_match=matches,artifact_unchanged_after_challenges=True)
            write(dest/'EVALUATION.json',evaluation)
            write(dest/'FILE_IO.json',{'probe':host.probe.meters,'execution':host.actual.meters,
                'checkpoint':host.checkpoint,'artifact_sha256':{p.name:sha(p) for p in sorted(artifacts.iterdir())}})
        write(dest/'RETAINED.json',result['retained']);artifact=json.loads((dest/'RETAINED.json').read_text())
        row={'case':case['id'],'policy':policy,'status':result['status'],'artifact_verified':matches,
            'queries':host.queries,'input_symbols':host.symbols,'acquisition_queries':host.aq,
            'challenge_queries':host.cq,'challenge_symbols':host.csym,'validation_queries':host.dq,
            'execution_actions':host.steps,'mismatches':len(result['mismatching_words']),'post_success_repair':result['repair'] is not None,
            'model_status':result['model_status'],'final_equivalent':evaluation['final_equivalence']['equivalent'] if evaluation['final_equivalence'] else None}
        write(dest/'SUMMARY.json',row);rows.append(row);print(json.dumps(row),flush=True)
    summary={'policy':policy,'tasks':rows,'successes':sum(r['artifact_verified'] for r in rows),
        'exact_models':sum(r['final_equivalent'] is True for r in rows),'goal_achieved':False,
        **{key:sum(r[key] for r in rows) for key in ('queries','input_symbols','execution_actions','challenge_queries','challenge_symbols')}}
    write(out/'SUMMARY.json',summary)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--policy',required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();run(Path.cwd(),args.output,args.policy)
