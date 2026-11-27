"""Private simulator host and post-run evaluator; never copied to agent."""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from kairo_r11.benchmark import write, evaluate
from kairo_r11.reference import execute, equivalence
from kairo_r12.benchmark import sha
from kairo_r13.benchmark import learn_in_process


def oracle(target, goal):
    # Independent evaluator search on private named-state table.
    queue = deque([(target['initial'], 0, 0)]); seen = set()
    while queue:
        state, count, length = queue.popleft()
        if count == len(goal['require']): return length
        if (state, count) in seen: continue
        seen.add((state, count))
        for next_state, output in target['transitions'][state].values():
            if output in goal['forbid']: continue
            updated = count + int(output == goal['require'][count])
            queue.append((next_state, updated, length + 1))
    return None


class Host:
    def __init__(self, worlds, tasks, protocol, policy, log):
        self.worlds=worlds; self.tasks=tasks; self.protocol=protocol; self.policy=policy; self.log=log
        self.index=-1; self.active=False; self.acquiring=False; self.acquisition=0
        self.events=[]; self.acquisitions=[]; self.queries=self.symbols=0; self.state=None

    def handle(self, request):
        op=request['op']
        if op=='start_task':
            assert not self.active and not self.acquiring
            self.index+=1; self.task=self.tasks[self.index]; assert request['task']==self.task['id']
            self.target=self.worlds[self.task['phase']]['model']; self.state=self.target['initial']
            self.active=True; self.actions=0; self.task_acquisitions=0; self.progress=0; self.violation=False; self.must_restart=False
        else:
            assert self.active and request['task']==self.task['id']
        response={'ok':True}
        if op=='begin_acquisition':
            assert not self.acquiring and self.policy in ('cold','repair')
            assert self.task_acquisitions < (1 if self.policy=='cold' else self.protocol['repair_limit'])
            if self.policy=='repair':
                assert self.actions>0
            else: assert self.actions==0
            self.task_acquisitions+=1; self.acquisition+=1; self.acquiring=True
            self.aq=self.asym=0; response={'acquisition':self.acquisition}
        elif op=='learn_query':
            assert self.acquiring
            word=request['word']; assert isinstance(word,list) and all(a in self.target['alphabet'] for a in word)
            limit=self.protocol['learning']
            if self.aq>=limit['query_budget'] or self.asym+len(word)>limit['symbol_budget']:
                return {'error':'budget_exhausted'}
            self.state=self.target['initial']; observed=[]
            for action in word:
                self.state, output=self.target['transitions'][self.state][action]; observed.append(output)
            response={'output':observed}; self.aq+=1; self.asym+=len(word); self.queries+=1; self.symbols+=len(word)
            self.log.write(json.dumps({'task':self.task['id'],'acquisition':self.acquisition,'word':word,'output':observed},sort_keys=True,separators=(',',':'))+'\n')
            return response
        elif op=='end_acquisition':
            assert self.acquiring and request['queries']==self.aq and request['symbols']==self.asym
            self.acquiring=False; self.must_restart=True
            self.acquisitions.append({'task':self.task['id'],'acquisition':self.acquisition,'queries':self.aq,'input_symbols':self.asym})
        elif op=='restart':
            assert not self.acquiring and self.must_restart and not self.violation
            self.state=self.target['initial']; self.progress=0; self.must_restart=False
        elif op=='step':
            assert not self.acquiring and not self.must_restart and not self.violation
            assert self.progress<len(self.task['goal']['require']) and self.actions<self.protocol['action_budget']
            action=request['action']; assert action in self.target['alphabet']
            self.state, output=self.target['transitions'][self.state][action]; self.actions+=1
            goal=self.task['goal']; self.violation=output in goal['forbid']
            if not self.violation and output==goal['require'][self.progress]: self.progress+=1
            response={'output':output}
        elif op=='end_task':
            assert not self.acquiring and not self.must_restart
            assert (request['status']=='success')==(self.progress==len(self.task['goal']['require']))
            assert (request['status']=='violation')==self.violation
            self.active=False
        elif op!='start_task': raise ValueError('unsupported operation')
        self.events.append({'request':request,'response':response})
        return response


def run_policy(root, output, worlds, tasks, protocol, policy, retained):
    output.mkdir(parents=True,exist_ok=False)
    files={'kairo_r11':('__init__.py','model.py','learn.py'),
        'kairo_r12':('__init__.py','transfer.py','compact.py'),
        'kairo_r13':('__init__.py','screen.py'),
        'kairo_r15':('__init__.py','planner.py','client.py')}
    bootstrap={'alphabet':worlds[0]['model']['alphabet'],'tasks':[{'id':t['id'],'goal':t['goal']} for t in tasks],
        'protocol':protocol,'policy':policy}
    if policy in ('open_loop','repair'): bootstrap['retained']=retained
    result=None
    with tempfile.TemporaryDirectory(prefix='kairo_r15_agent_') as temp:
        working=Path(temp)
        for package,names in files.items():
            (working/package).mkdir()
            for name in names: shutil.copyfile(root/package/name,working/package/name)
        copied=sorted(p.relative_to(working).as_posix() for p in working.rglob('*') if p.is_file())
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}; env.pop('PYTHONPATH',None)
        with (output/'QUERY_LOG.jsonl').open('w') as log, (output/'CHILD_STDERR.log').open('w') as err:
            host=Host(worlds,tasks,protocol,policy,log)
            process=subprocess.Popen([sys.executable,'-m','kairo_r15.client'],cwd=working,env=env,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,text=True,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                process.stdin.write(json.dumps(bootstrap)+'\n');process.stdin.flush()
                for line in process.stdout:
                    request=json.loads(line)
                    if request['op']=='result': result=request['result']; break
                    response=host.handle(request)
                    process.stdin.write(json.dumps(response)+'\n');process.stdin.flush()
                process.stdin.close(); exitcode=process.wait()
            finally:
                if process.poll() is None: process.terminate();process.wait()
                process.stdout.close()
                if not process.stdin.closed: process.stdin.close()
        assert result is not None and exitcode==0, 'agent failed; inspect stderr'
        assert not host.active and host.index==len(tasks)-1
    write(output/'BOOTSTRAP.json',bootstrap);write(output/'RESULT.json',result);write(output/'EVENTS.json',host.events)
    write(output/'ACQUISITIONS.json',host.acquisitions)
    write(output/'BOUNDARY.json',{'copied_files':copied,'bootstrap_fields':sorted(bootstrap),
        'private_files_copied':[],'teacher_equivalence_calls':0,'prior_labels_reused_for_acquisition':0,
        'child_exitcode':exitcode,'scope':'code and input separation, not OS confinement'})
    initial_cost=retained if policy in ('open_loop','repair') else {'queries':0,'input_symbols':0}
    rows=[]
    for task,episode in zip(tasks,result['episodes']):
        optimum=oracle(worlds[task['phase']]['model'],task['goal'])
        rows.append({'task':task['id'],'phase':task['phase'],'goal':task['goal']['label'],
            'feasible':optimum is not None,'optimal_actions':optimum,'status':episode['status'],
            'execution_actions':len(episode['actions']),'repairs':episode['repairs'],
            'mismatches':sum(a['predicted'] is not None and a['output']!=a['predicted'] for a in episode['actions'])})
    epoch_evaluations=[]
    for epoch in result['epochs']:
        task=next(t for t in tasks if t['id']==epoch['task'])
        epoch_evaluations.append({'acquisition':epoch['acquisition'],'task':task['id'],
            'exact_equivalence':equivalence(worlds[task['phase']]['model'],epoch['learning']['model']) if epoch['learning']['model'] else None})
    write(output/'EVALUATION.json',{'tasks':rows,'epochs':epoch_evaluations})
    summary={'policy':policy,'successes':sum(r['status']=='success' for r in rows),
        'feasible_tasks':sum(r['feasible'] for r in rows),'tasks':len(rows),
        'violations':sum(r['status']=='violation' for r in rows),
        'abstentions':sum(r['status']=='model_conditional_abstention' for r in rows),
        'execution_actions':sum(r['execution_actions'] for r in rows),
        'prediction_mismatches':sum(r['mismatches'] for r in rows),
        'acquisitions':len(host.acquisitions),'queries':host.queries,'input_symbols':host.symbols,
        'initial_queries_charged':initial_cost['queries'],'initial_symbols_charged':initial_cost['input_symbols'],
        'end_to_end_queries':host.queries+initial_cost['queries'],
        'end_to_end_input_symbols':host.symbols+initial_cost['input_symbols'],
        'task_resets':len(tasks),'execution_restarts':sum(e['request']['op']=='restart' for e in host.events)}
    write(output/'SUMMARY.json',summary);print(json.dumps(summary),flush=True)
    return summary


def run(root,output):
    data=root/'datasets/r15'; frozen=json.loads((data/'FREEZE.json').read_text())
    assert all(sha(data/name)==digest for name,digest in frozen['files'].items())
    assert sha(root/'R15_PROTOCOL.md')==frozen['protocol_markdown_sha256']
    assert sha(root/'kairo_r15/environment.py')==frozen['environment_sha256']
    worlds=json.loads((data/'private_worlds.json').read_text());tasks=json.loads((data/'TASKS.json').read_text())
    protocol=json.loads((data/'PROTOCOL.json').read_text());initial=output/'initial'
    if not initial.exists():
        initial.mkdir(parents=True)
        learned,records,boundary=learn_in_process(worlds[0]['model'],protocol['learning'],
            {'policy':'cold','access_words':[],'suffixes':[]},initial,'screened_learned',protocol['screening_query_budget'])
        write(initial/'LEARNING.json',learned);write(initial/'BOUNDARY.json',boundary)
        write(initial/'EVALUATION.json',evaluate(worlds[0]['model'],learned['model'],records,protocol['learning']))
    retained=json.loads((initial/'LEARNING.json').read_text())
    rows=[run_policy(root,output/p,worlds,tasks,protocol,p,retained) for p in protocol['policies']]
    write(output/'SUMMARY.json',{'goal_achieved':False,'policies':rows,
        'initial_acquisition_physically_executed_once':True,
        'accounting':'Initial acquisition charged once to each retained policy for comparison; not two physical acquisitions.',
        'scope':'authored deterministic resettable simulation with supplied formal output goals'})


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    run(Path.cwd(),parser.parse_args().output)
