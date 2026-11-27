"""Replay controller decisions against saved events and fresh real-file operations."""
import argparse
from collections import defaultdict
import io
import json
from pathlib import Path
import tempfile
from kairo_r11.benchmark import write
from kairo_r11.reference import execute
from kairo_r12.benchmark import sha
from kairo_r20.benchmark import Host as MemoryHost
from kairo_r21.audit import check_ledger
from .evidence import EvidenceLedger
from .file_backend import FileTools
from .file_benchmark import Host,frozen
from .file_client import run as file_run
from .memory_client import run as memory_run


def replay(run,boot,events,host):
    tape=iter(events)
    def call(request):
        event=next(tape);response=host.handle(request)
        assert event=={'request':request,'response':response};return response
    actual=run(boot,call);assert next(tape,None) is None
    return json.loads(json.dumps(actual))


def audit(root):
    data,load=frozen(root);read=lambda p:json.loads(p.read_text());counts=defaultdict(int);regressions=[];failures=[]
    for schedule in load('private_schedules.json'):
        for policy in ('validated_memory','unchecked_memory'):
            previous=None
            for task in schedule['tasks']:
                path=root/'results/r22/memory'/schedule['id']/policy/task['id']
                boot=read(path/'BOOTSTRAP.json');result=read(path/'RESULT.json');events=read(path/'EVENTS.json')
                target=schedule['worlds'][task['phase']]
                assert boot['memory']==previous and boot['goal']==task['goal'] and boot['protocol']==load('PROTOCOL.json')
                assert boot['retained']==load('INITIAL_LEARNING.json') and boot['alphabet']==target['alphabet']
                assert set(boot)=={'task','alphabet','goal','protocol','retained','macro','policy','memory'}
                host=MemoryHost(target,boot['protocol'],'hybrid',io.StringIO())
                assert replay(memory_run,boot,events,host)==result
                check_ledger(boot['macro']['macro'],result['memory'])
                assert result['memory']==read(path/'MEMORY.json')
                for event in events:
                    if event['request']['op']=='query':assert list(execute(target,event['request']['word']))==event['response']['outputs']
                old=read(root/'results/r21'/schedule['id']/policy/task['id']/'SUMMARY.json');new=read(path/'SUMMARY.json')
                delta={key:new[key]-old[key] for key in ('queries','input_symbols','execution_actions')}
                if any(value>0 for value in delta.values()):regressions.append({'schedule':schedule['id'],'policy':policy,'task':task['id'],'delta':delta})
                if result['status']!='success':failures.append({'schedule':schedule['id'],'policy':policy,'task':task['id'],'status':result['status']})
                previous=result['memory'];counts['memory_tasks']+=1;counts['memory_queries']+=host.queries
    for policy in load('FILE_PROTOCOL.json')['policies']:
        previous=retained=None
        for case in load('private_file_cases.json'):
            path=root/'results/r22/files'/policy/case['id'];boot=read(path/'BOOTSTRAP.json');result=read(path/'RESULT.json')
            events=read(path/'EVENTS.json');saved_io=read(path/'FILE_IO.json')
            assert boot['memory']==previous and boot['retained']==retained
            assert set(boot)=={'policy','protocol','alphabet','goal','retained','memory'}
            assert boot['protocol']==load('FILE_PROTOCOL.json') and boot['alphabet']==sorted(case['bindings'])
            assert boot['goal']=={'require':['report_verified'],'forbid':[]}
            boundary=read(path/'BOUNDARY.json');assert not boundary['private_files_copied']
            assert not any('backend' in p or 'benchmark' in p or 'private' in p for p in boundary['copied_files'])
            with tempfile.TemporaryDirectory(prefix='kairo_r22_audit_') as directory:
                make=lambda name:FileTools(Path(directory)/name,data/case['source'],data/case['expected'],case['bindings'])
                host=Host(make('probe'),make('actual'),boot['protocol'])
                assert replay(file_run,boot,events,host)==result
                assert saved_io['probe']==host.probe.meters and saved_io['execution']==host.actual.meters
                snapshot=host.actual.snapshot()
                assert set(snapshot)==set(saved_io['artifact_sha256'])
                for name,value in snapshot.items():
                    assert (path/'ARTIFACTS'/name).read_bytes()==bytes.fromhex(value)
                    assert sha(path/'ARTIFACTS'/name)==saved_io['artifact_sha256'][name]
                if result['status']=='success':assert bytes.fromhex(snapshot['report.csv'])==(data/case['expected']).read_bytes()
                counts['file_queries']+=host.queries;counts['file_input_symbols']+=host.symbols;counts['file_task_actions']+=host.steps
                for group in ('probe','execution'):
                    for key,value in saved_io[group].items():counts[f'file_{group}_{key}']+=value
            if result['memory']:
                ledger=EvidenceLedger(None,result['memory']);rebuilt=EvidenceLedger(None)
                for row in ledger.records:rebuilt.observe(row['word'],row['outputs'],row['kind'],row['task'])
                assert rebuilt.to_dict()==ledger.to_dict()
            previous=result['memory'];retained=result['retained']
            assert previous==read(path/'MEMORY.json') and retained==read(path/'RETAINED.json')
            counts['file_tasks']+=1
    assert counts['file_task_actions']==counts['file_execution_actions']
    return {'passed':True,'goal_achieved':False,'counts':dict(counts),'memory_cost_regressions':regressions,
        'memory_failures':failures,'scope':'Fresh controller/event replay and actual CSV file-operation/artifact audit; finite authored tasks.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    result=audit(Path.cwd());write(args.output,result);print(json.dumps({'passed':True,'counts':result['counts']}))
