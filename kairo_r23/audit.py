import argparse
from collections import defaultdict
import json
from pathlib import Path
import tempfile
from kairo_r11.benchmark import write
from kairo_r11.model import Model
from kairo_r11.reference import execute
from kairo_r12.benchmark import sha
from kairo_r22.file_backend import FileTools
from kairo_r22.audit import replay
from .benchmark import frozen
from .client import run
from .challenges import proposals
from .host import Host


def audit(root):
    data,load=frozen(root);read=lambda p:json.loads(p.read_text());counts=defaultdict(int);budgets={};rows=[]
    for policy in load('PROTOCOL.json')['policies']:
        previous=load('INITIAL_LEARNING.json')
        for ordinal,case in enumerate(load('private_cases.json')):
            path=root/'results/r23'/policy/case['id'];boot=read(path/'BOOTSTRAP.json');result=read(path/'RESULT.json')
            events=read(path/'EVENTS.json');saved=read(path/'FILE_IO.json');evaluation=read(path/'EVALUATION.json')
            assert set(boot)=={'policy','protocol','alphabet','ordinal','goal','retained'}
            assert boot=={'policy':policy,'protocol':load('PROTOCOL.json'),'alphabet':sorted(case['bindings']),
                'ordinal':ordinal,'goal':{'require':['report_verified'],'forbid':[]},'retained':previous}
            boundary=read(path/'BOUNDARY.json');assert boundary['fresh_process'] and not boundary['private_files_copied']
            assert not any('backend' in p or 'benchmark' in p or 'private' in p for p in boundary['copied_files'])
            with tempfile.TemporaryDirectory(prefix='kairo_r23_audit_') as directory:
                make=lambda name:FileTools(Path(directory)/name,data/case['source'],data/case['expected'],case['bindings'])
                host=Host(make('probe'),make('actual'),boot['protocol'])
                assert replay(run,boot,events,host)==result
                assert host.probe.meters==saved['probe'] and host.actual.meters==saved['execution']
                assert host.checkpoint==saved['checkpoint']==host.actual.snapshot()
                assert set(host.checkpoint)==set(saved['artifact_sha256'])
                for name,value in host.checkpoint.items():
                    assert bytes.fromhex(value)==(path/'ARTIFACTS'/name).read_bytes()
                    assert sha(path/'ARTIFACTS'/name)==saved['artifact_sha256'][name]
                if result['status']=='success':assert bytes.fromhex(host.checkpoint['report.csv'])==(data/case['expected']).read_bytes()
                counts['queries']+=host.queries;counts['input_symbols']+=host.symbols;counts['task_actions']+=host.steps
                for group in ('probe','execution'):
                    for key,value in saved[group].items():counts[f'{group}_{key}']+=value
            word=[r['action'] for r in result['actions']]
            generated=proposals(word,boot['alphabet'],policy,boot['protocol']['challenge_seed']+ordinal)
            if result['status']=='success':assert [{k:r[k] for k in ('word','kind','index')} for r in result['challenges']]==generated
            budgets[(policy,case['id'])]=[len(r['word']) for r in result['challenges']]
            model=Model.from_dict(result['base']['retained']['model']) if result['base']['retained'] else None
            mismatches=[]
            for row in result['challenges']:
                assert row['predicted']==list(model.run(row['word']))
                assert row['observed']==list(execute(evaluation['model'],row['word']))
                assert row['mismatch']==(row['predicted']!=row['observed'])
                if row['mismatch']:mismatches.append(row['word'])
            assert mismatches==result['mismatching_words']
            if mismatches:
                assert result['repair'] is not None
                feedback=result['repair']['task_feedback'];assert feedback['old_response_labels_loaded']==0
                assert set(map(tuple,feedback['priority_words']))==set(map(tuple,mismatches))
                counts['refuted_tasks']+=1
                if result['retained']:
                    assert feedback['all_consistent'] and result['repair_validation']['accepted']
                    final=Model.from_dict(result['retained']['model'])
                    for row in result['challenges']:
                        if row['mismatch']:assert list(final.run(row['word']))==row['observed']
                    counts['accepted_repairs']+=1
            assert result['retained']==read(path/'RETAINED.json');previous=result['retained']
            counts['tasks']+=1;counts['artifact_successes']+=result['status']=='success'
            counts['exact_models']+=evaluation['final_equivalence'] is not None and evaluation['final_equivalence']['equivalent']
            rows.append(read(path/'SUMMARY.json'))
    matching=[]
    for case in load('private_cases.json'):
        a=budgets[('random_challenges',case['id'])];b=budgets[('plan_challenges',case['id'])]
        matching.append({'case':case['id'],'random_lengths':a,'plan_lengths':b,'matched':a==b})
    assert counts['task_actions']==counts['execution_actions']
    return {'passed':True,'goal_achieved':False,'counts':dict(counts),'tasks':rows,'challenge_budget_comparison':matching,
        'scope':'Same-author fresh controller and actual file replay; evaluator witnesses never supplied to child.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    result=audit(Path.cwd());write(args.output,result);print(json.dumps({'passed':True,'counts':result['counts']}))
