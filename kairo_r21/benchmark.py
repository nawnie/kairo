"""Fresh process per task; private phase changes remain solely in the parent."""
import argparse
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from kairo_r11.benchmark import write
from kairo_r11.reference import execute
from kairo_r12.benchmark import sha
from kairo_r15.benchmark import oracle
from kairo_r15.client import digest
from kairo_r19.client import raw,satisfies
from kairo_r20.benchmark import Host


def profile_errors(memory,target,macro):
    if memory is None:return []
    errors=[]
    for n,row in memory['profile']['observed'].items():
        outputs=list(execute(target,raw(macro,int(n))))
        value=outputs[-len(macro['suffix']):]==macro['suffix_outputs']
        if value!=row['value']:errors.append(int(n))
    return errors


def run_task(root,out,target,task,protocol,initial,macro,policy,memory):
    out.mkdir(parents=True,exist_ok=False);goal=task['goal']
    boot={'task':task['id'],'alphabet':target['alphabet'],'goal':goal,'protocol':protocol,'retained':initial,
        'macro':{k:macro[k] for k in ('schema','macro','representation_grammar_supplied','global_world_model')},'policy':policy}
    if policy!='stateless_hybrid':boot['memory']=memory
    files={'kairo_r11':['__init__.py','model.py','learn.py'],'kairo_r12':['__init__.py','transfer.py','compact.py'],
        'kairo_r13':['__init__.py','screen.py'],'kairo_r15':['__init__.py','planner.py','client.py'],
        'kairo_r18':['__init__.py','feedback.py'],'kairo_r19':['__init__.py','client.py'],
        'kairo_r20':['__init__.py','client.py'],'kairo_r21':['__init__.py','client.py','evidence.py']}
    result=None
    with tempfile.TemporaryDirectory(prefix='kairo_r21_agent_') as directory:
        working=Path(directory);copied=[]
        for package,names in files.items():
            (working/package).mkdir()
            for name in names:shutil.copyfile(root/package/name,working/package/name);copied.append(package+'/'+name)
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'};env.pop('PYTHONPATH',None)
        with (out/'CHILD_STDERR.log').open('w') as err:
            host=Host(target,protocol,'hybrid',io.StringIO())
            process=subprocess.Popen([sys.executable,'-m','kairo_r21.client'],cwd=working,env=env,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,text=True,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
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
        assert result is not None and code==0, 'agent failed; inspect stderr'
    assert host.aq==0 and result['queries']==host.queries and result['input_symbols']==host.symbols
    write(out/'BOOTSTRAP.json',boot);write(out/'RESULT.json',result);write(out/'EVENTS.json',host.events)
    write(out/'MEMORY.json',result['memory'])
    write(out/'BOUNDARY.json',{'copied_files':copied,'private_files_copied':[],'child_exitcode':code,
        'fresh_process_for_this_task':True,'input_memory_sha256':digest(memory) if memory else None,
        'output_memory_sha256':digest(result['memory']) if result['memory'] else None,
        'scope':'code/input separation and serialized process restoration, not OS confinement'})
    optimum=oracle(target,goal)
    attempts=[]
    for row in result['archive_attempts']:
        proposal=row['proposal'];observed=list(execute(target,proposal['word']))
        attempts.append({'source_epoch':proposal['source_epoch'],'labels_match_current_world':observed==proposal['outputs'],
            'goal_met_in_current_world':satisfies(goal,observed)})
    evaluation={'optimal_actions':optimum,'feasible':optimum is not None and optimum<=40,
        'prior_profile_current_world_errors':profile_errors(memory,target,macro['macro']),
        'final_profile_current_world_errors':profile_errors(result['memory'],target,macro['macro']),
        'archive_proposal_evaluations':attempts}
    write(out/'EVALUATION.json',evaluation)
    summary={'task':task['id'],'policy':policy,'status':result['status'],'source':result['source'],
        'feasible':evaluation['feasible'],'queries':host.queries,'input_symbols':host.symbols,
        'execution_actions':host.steps,'task_resets':host.resets,'archive_attempts':len(attempts),
        'archive_validation_failures':sum(r['validated'] and not r.get('accepted',False) for r in result['archive_attempts']),
        'stale_archive_proposals':sum(not r['labels_match_current_world'] for r in attempts),
        'new_epoch_conflicts':result['new_epoch_conflicts'],
        'final_profile_errors':len(evaluation['final_profile_current_world_errors'])}
    write(out/'SUMMARY.json',summary);return summary


def run(root,out,schedule_id):
    data=root/'datasets/r21';load=lambda n:json.loads((data/n).read_text())
    freeze=load('FREEZE.json');assert all(sha(data/n)==value for n,value in freeze['files'].items())
    assert sha(root/'R21_PROTOCOL.md')==freeze['protocol_sha256']
    schedule=next(s for s in load('private_schedules.json') if s['id']==schedule_id)
    protocol=load('PROTOCOL.json');initial=load('INITIAL_LEARNING.json');macro=load('MACRO.json');summary=[]
    for policy in protocol['policies']:
        rows=[];memory=None
        for task in schedule['tasks']:
            dest=out/policy/task['id']
            rows.append(run_task(root,dest,schedule['worlds'][task['phase']],task,protocol,initial,macro,policy,memory))
            memory=json.loads((dest/'MEMORY.json').read_text())
        row={'policy':policy,'tasks':rows,'successes':sum(r['status']=='success' for r in rows),
            'feasible_tasks':sum(r['feasible'] for r in rows),'queries':sum(r['queries'] for r in rows),
            'input_symbols':sum(r['input_symbols'] for r in rows),'execution_actions':sum(r['execution_actions'] for r in rows)}
        write(out/policy/'SUMMARY.json',row);summary.append(row)
    write(out/'SUMMARY.json',{'schedule':schedule_id,'goal_achieved':False,'policies':summary})
    print(json.dumps({'schedule':schedule_id,'policies':[{k:v for k,v in p.items() if k!='tasks'} for p in summary]}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--schedule',required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();run(Path.cwd(),args.output,args.schedule)
