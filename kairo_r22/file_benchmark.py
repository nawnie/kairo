"""Metered real-file host; evaluator exploration only after each learner exits."""
import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path
import tempfile
from kairo_r11.benchmark import write
from kairo_r11.reference import equivalence
from kairo_r12.benchmark import sha
from .file_backend import FileTools,explore
from .process import child


class Host:
    def __init__(self,probe,actual,protocol):
        self.probe=probe;self.actual=actual;self.protocol=protocol;self.events=[]
        self.queries=self.symbols=self.aq=self.asym=self.dq=self.steps=self.resets=0
        self.acquiring=False;self.acquisitions=0

    def handle(self,request):
        op=request['op'];p=self.protocol
        if op=='begin_acquisition':
            assert not self.acquiring and self.acquisitions==0
            self.acquiring=True;self.acquisitions+=1;response={}
        elif op=='end_acquisition':
            assert self.acquiring and request['queries']==self.aq and request['symbols']==self.asym
            self.acquiring=False;response={}
        elif op=='query':
            word=request['word'];assert all(a in self.probe.bindings for a in word)
            assert self.queries+1<=p['total_queries'] and self.symbols+len(word)<=p['total_symbols']
            if self.acquiring:
                assert request['purpose']=='acquisition'
                assert self.aq+1<=p['learning']['query_budget'] and self.asym+len(word)<=p['learning']['symbol_budget']
                self.aq+=1;self.asym+=len(word)
            else:
                assert request['purpose']=='validation' and len(word)<=p['action_budget'] and self.dq+1<=p['decision_queries']
                self.dq+=1
            self.queries+=1;self.symbols+=len(word);self.probe.reset()
            response={'outputs':[self.probe.step(a) for a in word]}
        elif op=='restart':
            assert not self.acquiring and self.resets==0
            self.actual.reset();self.resets+=1;response={}
        elif op=='step':
            assert self.resets==1 and self.steps<p['action_budget'] and request['action'] in self.actual.bindings
            self.steps+=1;response={'output':self.actual.step(request['action'])}
        else:raise ValueError(op)
        self.events.append({'request':request,'response':response});return response


def frozen(root):
    data=root/'datasets/r22';load=lambda name:json.loads((data/name).read_text())
    f=load('FREEZE.json')
    assert all(sha(data/name)==value for name,value in f['files'].items())
    assert sha(root/'R22_PROTOCOL.md')==f['protocol_sha256']
    assert all(sha(root/name)==value for name,value in f['sources'].items())
    return data,load


def run(root,out):
    data,load=frozen(root);protocol=load('FILE_PROTOCOL.json');cases=load('private_file_cases.json');all_rows=[]
    for policy in protocol['policies']:
        artifact=memory=None;rows=[]
        for case in cases:
            dest=out/policy/case['id'];boot={'policy':policy,'protocol':protocol,'alphabet':sorted(case['bindings']),
                'goal':{'require':['report_verified'],'forbid':[]},'retained':artifact,'memory':memory}
            with tempfile.TemporaryDirectory(prefix='kairo_r22_files_') as directory:
                working=Path(directory)
                make=lambda name:FileTools(working/name,data/case['source'],data/case['expected'],case['bindings'])
                host=Host(make('probe'),make('actual'),protocol)
                result=child(root,dest,boot,host,'kairo_r22.file_client')
                assert result['queries']==host.queries and result['input_symbols']==host.symbols and not host.acquiring
                artifacts=dest/'ARTIFACTS';artifacts.mkdir()
                for name,value in host.actual.snapshot().items():(artifacts/name).write_bytes(bytes.fromhex(value))
                report=artifacts/'report.csv';matches=report.exists() and report.read_bytes()==(data/case['expected']).read_bytes()
                values={}
                if report.exists():
                    with report.open(newline='',encoding='utf-8') as stream:
                        values={r['region']:int(Decimal(r['revenue'])*100) for r in csv.DictReader(stream)}
                assert (result['status']=='success')==matches
                assert not matches or values==case['expected_cents']
                evaluation=explore(make('evaluator'),protocol['state_cap'])
                model=result['retained']['model'] if result['retained'] else None
                evaluation['equivalence']=equivalence(evaluation['model'],model) if evaluation['complete'] and model else None
                evaluation['artifact_bytes_match']=matches;evaluation['artifact_cents']=values
                write(dest/'EVALUATION.json',evaluation)
                write(dest/'FILE_IO.json',{'probe':host.probe.meters,'execution':host.actual.meters,
                    'artifact_sha256':{p.name:sha(p) for p in sorted(artifacts.iterdir())},
                    'scope':'Actual file backend operations; evaluator exploration and artifact retention excluded.'})
            write(dest/'MEMORY.json',result['memory']);write(dest/'RETAINED.json',result['retained'])
            memory=json.loads((dest/'MEMORY.json').read_text());artifact=json.loads((dest/'RETAINED.json').read_text())
            row={'case':case['id'],'policy':policy,'status':result['status'],'source':result['source'],
                'queries':host.queries,'input_symbols':host.symbols,'acquisition_queries':host.aq,
                'validation_queries':host.dq,'execution_actions':host.steps,'artifact_verified':matches,
                'model_equivalent':evaluation['equivalence']['equivalent'] if evaluation['equivalence'] else None,
                'reachable_file_states':evaluation['states']}
            write(dest/'SUMMARY.json',row);rows.append(row);print(json.dumps(row),flush=True)
        total={'policy':policy,'tasks':rows,'successes':sum(r['artifact_verified'] for r in rows),
            **{key:sum(r[key] for r in rows) for key in ('queries','input_symbols','execution_actions')}}
        write(out/policy/'SUMMARY.json',total);all_rows.append(total)
    write(out/'SUMMARY.json',{'policies':all_rows,'goal_achieved':False,'source_kind':'Authored CSV fixtures; actual file operations.'})


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();run(Path.cwd(),args.output)
