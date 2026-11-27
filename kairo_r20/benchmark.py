"""Metered parent simulator with a physically separate learner working directory."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from kairo_r11.benchmark import write
from kairo_r11.reference import execute,equivalence
from kairo_r12.benchmark import sha
from kairo_r15.benchmark import oracle
from kairo_r19.client import raw


class Host:
    def __init__(self,target,protocol,policy,log):
        self.target=target;self.protocol=protocol;self.policy=policy;self.log=log;self.events=[]
        self.queries=self.symbols=self.aq=self.asym=self.steps=self.resets=0
        self.acquiring=False;self.acquired=False;self.state=None

    def handle(self,request):
        op=request['op']
        if op in ('query','learn_query'):
            assert self.resets==0 and self.steps==0
            word=request['word'];assert isinstance(word,list) and all(a in self.target['alphabet'] for a in word)
            if op=='query':
                bounds=self.protocol['local'];assert not self.acquiring and len(word)<=bounds['word_limit']
                assert self.queries<bounds['query_budget'] and self.symbols+len(word)<=bounds['symbol_budget']
                self.queries+=1;self.symbols+=len(word)
            else:
                bounds=self.protocol['learning'];assert self.acquiring
                assert self.aq<bounds['query_budget'] and self.asym+len(word)<=bounds['symbol_budget']
                self.aq+=1;self.asym+=len(word)
            response={'outputs':list(execute(self.target,word))}
            if op=='learn_query':
                self.log.write(json.dumps({'word':word,'outputs':response['outputs']},sort_keys=True,separators=(',',':'))+'\n')
                return response
        elif op=='begin_acquisition':
            assert self.policy=='model_preflight' and not self.acquired and not self.acquiring and self.resets==0
            self.acquiring=True;response={'ok':True}
        elif op=='end_acquisition':
            assert self.acquiring and request['queries']==self.aq and request['input_symbols']==self.asym
            self.acquiring=False;self.acquired=True;response={'ok':True}
        elif op=='restart':
            assert self.resets==0 and not self.acquiring
            self.state=self.target['initial'];self.resets+=1;response={'reset':True}
        elif op=='step':
            assert self.resets==1 and not self.acquiring and self.steps<self.protocol['action_budget']
            self.state,output=self.target['transitions'][self.state][request['action']]
            self.steps+=1;response={'output':output}
        else:raise ValueError(op)
        self.events.append({'request':request,'response':response});return response


def run_policy(root,out,case,protocol,retained,macro,policy):
    out.mkdir(parents=True,exist_ok=False)
    target=case['model'];goal=case['goal']
    boot={'alphabet':target['alphabet'],'goal':goal,'protocol':protocol,'retained':retained,'policy':policy}
    if policy=='hybrid':boot['macro']={k:macro[k] for k in ('schema','macro','representation_grammar_supplied','global_world_model')}
    files={'kairo_r11':['__init__.py','model.py','learn.py'],'kairo_r12':['__init__.py','transfer.py','compact.py'],
        'kairo_r13':['__init__.py','screen.py'],'kairo_r15':['__init__.py','planner.py','client.py'],
        'kairo_r18':['__init__.py','feedback.py'],'kairo_r19':['__init__.py','client.py'],'kairo_r20':['__init__.py','client.py']}
    result=None
    with tempfile.TemporaryDirectory(prefix='kairo_r20_agent_') as directory:
        working=Path(directory);copied=[]
        for package,names in files.items():
            (working/package).mkdir()
            for name in names:shutil.copyfile(root/package/name,working/package/name);copied.append(package+'/'+name)
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'};env.pop('PYTHONPATH',None)
        with (out/'LEARN_QUERIES.jsonl').open('w') as log,(out/'CHILD_STDERR.log').open('w') as err:
            host=Host(target,protocol,policy,log)
            process=subprocess.Popen([sys.executable,'-m','kairo_r20.client'],cwd=working,env=env,stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,stderr=err,text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                process.stdin.write(json.dumps(boot)+'\n');process.stdin.flush()
                for line in process.stdout:
                    request=json.loads(line)
                    if request['op']=='result':result=request['result'];break
                    process.stdin.write(json.dumps(host.handle(request))+'\n');process.stdin.flush()
                process.stdin.close();code=process.wait()
            finally:
                if process.poll() is None:process.terminate();process.wait()
                process.stdout.close()
                if not process.stdin.closed:process.stdin.close()
        assert result is not None and code==0, 'child failed; inspect stderr'
    assert result['queries']==host.queries and result['input_symbols']==host.symbols
    write(out/'BOOTSTRAP.json',boot);write(out/'RESULT.json',result);write(out/'EVENTS.json',host.events)
    write(out/'BOUNDARY.json',{'copied_files':copied,'private_files_copied':[],'child_exitcode':code,
        'scope':'code/input separation, not OS confinement','teacher_equivalence_calls':0})
    optimum=oracle(target,goal);learned=result['learning'];exact=equivalence(target,learned['model']) if learned and learned['model'] else None
    profile_errors=[]
    if result['macro'] and result['macro']['hypothesis']['status']=='conditional_monotonic':
        m=macro['macro'];threshold=result['macro']['hypothesis']['threshold']
        for k in range(33):
            value=list(execute(target,raw(m,k)))[-len(m['suffix']):]==m['suffix_outputs']
            if value != (threshold is None or k<threshold):profile_errors.append(k)
    evaluation={'optimal_actions':optimum,'feasible_within_budget':optimum is not None and optimum<=protocol['action_budget'],
        'acquired_model_equivalence':exact,'macro_conditional_profile_errors':profile_errors}
    write(out/'EVALUATION.json',evaluation)
    summary={'policy':policy,'status':result['status'],'stop':result['stop'],'feasible':evaluation['feasible_within_budget'],
        'selected_source':result['selected_source'],'local_queries':host.queries,'local_symbols':host.symbols,
        'acquisition_queries':host.aq,'acquisition_symbols':host.asym,'fresh_queries':host.queries+host.aq,
        'fresh_input_symbols':host.symbols+host.asym,'execution_actions':host.steps,'task_resets':host.resets,
        'acquisitions':int(host.acquired),'failed_validations':sum(not v['accepted'] for v in result['validations']),
        'wrong_macro_profile':bool(profile_errors),'nonexact_acquired_model':exact is not None and not exact['equivalent'],
        'feedback_rejected':learned is not None and learned['model'] is None,
        'insertions_tested':sum(v['source']=='insertion' for v in result['validations'])}
    write(out/'SUMMARY.json',summary);return summary


def run(root,out,case_id):
    data=root/'datasets/r20';load=lambda name:json.loads((data/name).read_text())
    freeze=load('FREEZE.json');assert all(sha(data/name)==value for name,value in freeze['files'].items())
    assert sha(root/'R20_PROTOCOL.md')==freeze['protocol_sha256'] and sha(root/'kairo_r20/environment.py')==freeze['environment_sha256']
    case=next(c for c in load('private_cases.json') if c['id']==case_id);protocol=load('PROTOCOL.json')
    rows=[run_policy(root,out/p,case,protocol,load('INITIAL_LEARNING.json'),load('MACRO.json'),p) for p in protocol['policies']]
    write(out/'SUMMARY.json',{'case':case_id,'group':case['group'],'goal_achieved':False,'policies':rows})
    print(json.dumps({'case':case_id,'policies':rows}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--case',required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();run(Path.cwd(),args.output,args.case)
