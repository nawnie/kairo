"""Private R17 simulator host; recognition is performed in separate children."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from kairo_r11.benchmark import write
from kairo_r11.reference import equivalence
from kairo_r12.benchmark import sha
from kairo_r15.benchmark import oracle
from kairo_r15.client import digest
from kairo_r16.benchmark import ChallengeHost


class RecognitionHost(ChallengeHost):
    def __init__(self,*args):
        super().__init__(*args)
        self.recognizing=False;self.recognition_attempts=0
        self.rq={'discrimination':0,'guard':0};self.rs={'discrimination':0,'guard':0}

    def handle(self,request):
        op=request['op']
        if op=='begin_recognition':
            assert self.active and request['task']==self.task['id'] and self.policy in ('discriminate','guarded')
            assert not self.recognizing and not self.acquiring and not self.violation
            assert self.recognition_attempts<self.protocol['recognition_limit']
            assert self.actions>0 or self.challenge_found
            self.recognition_attempts+=1;self.recognizing=True
            self.arq={'discrimination':0,'guard':0};self.ars={'discrimination':0,'guard':0}
            response={'ok':True}
        elif op=='recognition_query':
            assert self.active and request['task']==self.task['id'] and self.recognizing
            kind=request['kind'];assert kind in self.rq
            assert kind!='guard' or self.policy=='guarded'
            word=request['word'];assert isinstance(word,list) and all(a in self.target['alphabet'] for a in word)
            assert len(word)<=self.protocol['recognition_word_limit']
            assert self.arq[kind]<self.protocol[kind+'_queries'] and self.ars[kind]+len(word)<=self.protocol[kind+'_symbols']
            self.state=self.target['initial'];observed=[]
            for action in word:
                self.state,output=self.target['transitions'][self.state][action];observed.append(output)
            self.arq[kind]+=1;self.ars[kind]+=len(word);self.rq[kind]+=1;self.rs[kind]+=len(word)
            self.must_restart=True;response={'output':observed}
        elif op=='end_recognition':
            assert self.active and request['task']==self.task['id'] and self.recognizing
            self.recognizing=False;self.must_restart=True
            if request['selected_hash'] is not None:self.challenge_found=False
            response={'ok':True}
        else:
            assert not self.recognizing
            policy=self.policy
            try:
                if self.policy in ('discriminate','guarded'):self.policy='history'
                response=super().handle(request)
            finally:self.policy=policy
            if op=='start_task':self.recognition_attempts=0
            return response
        self.events.append({'request':request,'response':response});return response


def run_policy(root, output, worlds, tasks, protocol, policy, retained, random_seed):
    output.mkdir(parents=True,exist_ok=False)
    files={'kairo_r11':('__init__.py','model.py','learn.py'),
        'kairo_r12':('__init__.py','transfer.py','compact.py'),
        'kairo_r13':('__init__.py','screen.py'),
        'kairo_r15':('__init__.py','planner.py','client.py'),
        'kairo_r16':('__init__.py','history.py','client.py'),
        'kairo_r17':('__init__.py','recognize.py','client.py')}
    bootstrap={'alphabet':worlds[0]['model']['alphabet'],'tasks':[{'id':t['id'],'goal':t['goal']} for t in tasks],
        'protocol':protocol,'policy':policy,'random_seed':random_seed}
    if policy!='cold': bootstrap['retained']=retained
    result=None
    with tempfile.TemporaryDirectory(prefix='kairo_r17_agent_') as temp:
        working=Path(temp)
        for package,names in files.items():
            (working/package).mkdir()
            for name in names: shutil.copyfile(root/package/name,working/package/name)
        copied=sorted(p.relative_to(working).as_posix() for p in working.rglob('*') if p.is_file())
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}; env.pop('PYTHONPATH',None)
        with (output/'QUERY_LOG.jsonl').open('w') as log, (output/'CHILD_STDERR.log').open('w') as err:
            host=RecognitionHost(worlds,tasks,protocol,policy,log)
            process=subprocess.Popen([sys.executable,'-m','kairo_r17.client'],cwd=working,env=env,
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
    initial_cost=retained if policy!='cold' else {'queries':0,'input_symbols':0}
    rows=[]
    for task,episode in zip(tasks,result['episodes']):
        optimum=oracle(worlds[task['phase']]['model'],task['goal'])
        rows.append({'task':task['id'],'phase':task['phase'],'goal':task['goal']['label'],
            'feasible':optimum is not None,'optimal_actions':optimum,'status':episode['status'],
            'execution_actions':len(episode['actions']),'repairs':episode['repairs'],
            'mismatches':sum(a['predicted'] is not None and a['output']!=a['predicted'] for a in episode['actions']),
            'false_abstention':episode['status']=='model_conditional_abstention' and optimum is not None})
    epoch_evaluations=[]
    for epoch in result['epochs']:
        task=next(t for t in tasks if t['id']==epoch['task'])
        epoch_evaluations.append({'acquisition':epoch['acquisition'],'task':task['id'],
            'exact_equivalence':equivalence(worlds[task['phase']]['model'],epoch['learning']['model']) if epoch['learning']['model'] else None})
    artifacts={digest(retained):retained}
    artifacts.update({e['learning_sha256']:e['learning'] for e in result['epochs']})
    recognition_evaluations=[]
    for task,episode in zip(tasks,result['episodes']):
        target=worlds[task['phase']]['model']
        for recognition in episode['recognitions']:
            matches={key:equivalence(target,artifacts[key]['model'])['equivalent'] for key in recognition['pool_hashes']}
            selected=recognition['selected_hash']
            recognition_evaluations.append({'task':task['id'],'status':recognition['status'],
                'pool_exact_matches':matches,'world_matches_any_archived_model':any(matches.values()),
                'selected_hash':selected,'selected_exact':matches[selected] if selected else None})
    write(output/'EVALUATION.json',{'tasks':rows,'epochs':epoch_evaluations,'recognitions':recognition_evaluations})
    summary={'policy':policy,'successes':sum(r['status']=='success' for r in rows),
        'feasible_tasks':sum(r['feasible'] for r in rows),'tasks':len(rows),
        'violations':sum(r['status']=='violation' for r in rows),
        'abstentions':sum(r['status']=='model_conditional_abstention' for r in rows),
        'execution_actions':sum(r['execution_actions'] for r in rows),
        'false_abstentions':sum(r['false_abstention'] for r in rows),
        'challenge_queries':host.challenge_queries,'challenge_input_symbols':host.challenge_symbols,
        'challenge_mismatches':host.challenge_mismatches,
        'discrimination_queries':host.rq['discrimination'],'discrimination_symbols':host.rs['discrimination'],
        'guard_queries':host.rq['guard'],'guard_symbols':host.rs['guard'],
        'recognitions':len(recognition_evaluations),'switches':sum(r['selected_hash'] is not None for r in recognition_evaluations),
        'wrong_provisional_switches':sum(r['selected_exact'] is False for r in recognition_evaluations),
        'novel_world_recognitions':sum(not r['world_matches_any_archived_model'] for r in recognition_evaluations),
        'prediction_mismatches':sum(r['mismatches'] for r in rows),
        'acquisitions':len(host.acquisitions),'queries':host.queries,'input_symbols':host.symbols,
        'initial_queries_charged':initial_cost['queries'],'initial_symbols_charged':initial_cost['input_symbols'],
        'end_to_end_queries':host.queries+host.challenge_queries+sum(host.rq.values())+initial_cost['queries'],
        'end_to_end_input_symbols':host.symbols+host.challenge_symbols+sum(host.rs.values())+initial_cost['input_symbols'],
        'task_resets':len(tasks),'execution_restarts':sum(e['request']['op']=='restart' for e in host.events)}
    write(output/'SUMMARY.json',summary);print(json.dumps(summary),flush=True)
    return summary



def run(root,output,case_id):
    data=root/'datasets/r17';frozen=json.loads((data/'FREEZE.json').read_text())
    assert all(sha(data/name)==digest for name,digest in frozen['files'].items())
    assert sha(root/'R17_PROTOCOL.md')==frozen['protocol_markdown_sha256']
    worlds=json.loads((data/'private_worlds.json').read_text())
    case=next(c for c in json.loads((data/'CASES.json').read_text()) if c['id']==case_id)
    protocol=json.loads((data/'PROTOCOL.json').read_text());retained=json.loads((data/'INITIAL_LEARNING.json').read_text())
    rows=[run_policy(root,output/p,worlds,case['tasks'],protocol,p,retained,case['random_seed']) for p in protocol['policies']]
    write(output/'SUMMARY.json',{'case':case_id,'goal_achieved':False,'policies':rows,
        'initial_acquisition_physically_executed_in_r17':False,
        'accounting':'Historical initial acquisition charged once per retained-policy presentation, not physically executed in R17.',
        'scope':'Related presentations of one authored resettable world; formal goals supplied.'})


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--case',required=True)
    args=p.parse_args();run(Path.cwd(),args.output,args.case)
