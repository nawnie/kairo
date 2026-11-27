"""Fresh event/ledger replay with direct private-table checks and artifact lineage."""
import argparse
from collections import defaultdict
import io
import json
from pathlib import Path
from kairo_r11.benchmark import write
from kairo_r11.reference import execute
from kairo_r12.benchmark import sha
from kairo_r15.benchmark import oracle
from kairo_r15.client import digest
from kairo_r15.planner import advance
from kairo_r19.client import satisfies
from kairo_r20.benchmark import Host
from kairo_r20.client import run as original_hybrid
from .client import run
from .evidence import Ledger
from .replay import replay
from .benchmark import profile_errors


def check_ledger(macro,artifact):
    if artifact is None:return
    ledger=Ledger(macro,artifact);assert ledger.to_dict()==artifact
    # Rebuild the entire epoch sequence independently from retained observations.
    rebuilt=Ledger(macro)
    for row in artifact['records']:
        assert row['id']==len(rebuilt.records)
        rebuilt.observe(row['word'],row['outputs'],row['kind'],row['task'])
        assert rebuilt.records[-1]==row
    assert rebuilt.epoch==artifact['epoch'] and rebuilt.conflicts==artifact['conflicts']
    assert rebuilt.profile()==artifact['profile']
    for h in artifact['hypotheses']:
        if h['status']=='refuted':
            witness=h['witness'];row=artifact['records'][witness['record_id']]
            assert row['epoch']==h['epoch'] and ledger.raw_count(row['word'])==witness['count']
            observed=row['outputs'][-len(macro['suffix']):]==macro['suffix_outputs']
            predicted=h['claim']['threshold'] is None or witness['count']<h['claim']['threshold']
            assert witness['observed']==observed and witness['predicted']==predicted and observed!=predicted
        elif h['status']=='conditional_unrefuted':
            assert h['epoch']==artifact['epoch']
            threshold=h['claim']['threshold']
            assert all(v['value']==(threshold is None or int(n)<threshold) for n,v in artifact['profile']['observed'].items() if int(n)<=32)


def audit(root):
    load=lambda p:json.loads(p.read_text());data=root/'datasets/r21';frozen=load(data/'FREEZE.json')
    assert all(sha(root/name)==value for name,value in frozen['sources'].items())
    macro=load(data/'MACRO.json');initial=load(data/'INITIAL_LEARNING.json');protocol=load(data/'PROTOCOL.json')
    correction=replay(root);assert correction==load(root/'results/r21/replay/R20_CORRECTIONS.json')
    for row in correction['cases']:check_ledger(macro['macro'],row['ledger'])
    counts=defaultdict(int);counts['offline_refuted_profiles']=correction['refuted_profiles'];schedules=[]
    for schedule in load(data/'private_schedules.json'):
        recorded=[]
        for policy in protocol['policies']:
            previous=None
            for task in schedule['tasks']:
                target=schedule['worlds'][task['phase']];goal=task['goal']
                path=root/'results/r21'/schedule['id']/policy/task['id']
                boot=load(path/'BOOTSTRAP.json');result=load(path/'RESULT.json');events=load(path/'EVENTS.json')
                assert boot['goal']==goal and boot['task']==task['id'] and boot['protocol']==protocol
                assert boot['retained']==initial and boot['alphabet']==target['alphabet'] and boot['policy']==policy
                assert set(boot)==({'task','goal','protocol','retained','macro','alphabet','policy'} | ({'memory'} if policy!='stateless_hybrid' else set()))
                assert boot.get('memory')==previous
                host=Host(target,protocol,'hybrid',io.StringIO());tape=iter(events)
                def call(request):
                    event=next(tape);response=host.handle(request)
                    assert event=={'request':request,'response':response};return response
                actual=run(boot,call);assert next(tape,None) is None
                assert json.loads(json.dumps(actual))==result
                if policy=='stateless_hybrid':
                    original_tape=iter(events)
                    def original_call(request):
                        event=next(original_tape);assert request==event['request'];return event['response']
                    original=original_hybrid({**boot,'policy':'hybrid'},original_call)
                    assert json.loads(json.dumps(original))==result['fallback'] and next(original_tape,None) is None
                    counts['original_r20_parity_tasks']+=1
                state=target['initial'];progress=0;violation=False
                for row in result['actions']:
                    state,output=target['transitions'][state][row['action']];progress,bad=advance(goal,progress,output);violation|=bad
                    assert row=={'action':row['action'],'output':output,'progress':progress}
                assert (result['status']=='success')==(progress==len(goal['require']))
                assert (result['status']=='violation')==violation
                attempts=[]
                for row in result['archive_attempts']:
                    proposal=row['proposal'];source=previous['records'][proposal['record_id']]
                    n=len(proposal['word']);assert proposal['word']==source['word'][:n] and proposal['outputs']==source['outputs'][:n]
                    assert satisfies(goal,proposal['outputs'])
                    observed=list(execute(target,proposal['word']))
                    if row['validated']:assert row['observed']==observed and row['accepted']==satisfies(goal,observed)
                    attempts.append({'source_epoch':proposal['source_epoch'],'labels_match_current_world':observed==proposal['outputs'],
                        'goal_met_in_current_world':satisfies(goal,observed)})
                check_ledger(macro['macro'],result['memory'])
                assert result['memory']==load(path/'MEMORY.json')
                if result['memory']:
                    old=len(previous['records']) if previous else 0
                    added=result['memory']['records'][old:]
                    observations=[];word=[];outputs=[]
                    for event in events:
                        req,res=event['request'],event['response']
                        if req['op']=='query':observations.append(('query',req['word'],res['outputs']))
                        elif req['op']=='restart':word=[];outputs=[]
                        elif req['op']=='step':
                            word=word+[req['action']];outputs=outputs+[res['output']];observations.append(('execution_prefix',word,outputs))
                    assert [(r['kind'],r['word'],r['outputs']) for r in added]==observations
                    counts['serialized_memory_outputs']+=1
                    counts['nonempty_memory_restorations']+=previous is not None
                optimum=oracle(target,goal)
                evaluation={'optimal_actions':optimum,'feasible':optimum is not None and optimum<=40,
                    'prior_profile_current_world_errors':profile_errors(previous,target,macro['macro']),
                    'final_profile_current_world_errors':profile_errors(result['memory'],target,macro['macro']),
                    'archive_proposal_evaluations':attempts}
                assert evaluation==load(path/'EVALUATION.json')
                summary=load(path/'SUMMARY.json');assert summary['queries']==host.queries and summary['input_symbols']==host.symbols
                assert summary['execution_actions']==host.steps and summary['status']==result['status']
                boundary=load(path/'BOUNDARY.json')
                assert boundary['input_memory_sha256']==(digest(previous) if previous else None)
                assert boundary['output_memory_sha256']==(digest(result['memory']) if result['memory'] else None)
                assert not boundary['private_files_copied'] and boundary['fresh_process_for_this_task'] and boundary['child_exitcode']==0
                assert not any(any(x in name for x in ('environment','benchmark','private','datasets')) for name in boundary['copied_files'])
                previous=load(path/'MEMORY.json')
                for key,value in {'tasks':1,'queries':host.queries,'input_symbols':host.symbols,'execution_actions':host.steps,
                    'resets':host.resets,'epoch_conflicts':result['new_epoch_conflicts'],'final_profile_errors':len(evaluation['final_profile_current_world_errors'])}.items():counts[key]+=value
                recorded.append({'policy':policy,'task':task['id'],'status':result['status'],'queries':host.queries,
                    'epoch_conflicts':result['new_epoch_conflicts'],'final_profile_errors':evaluation['final_profile_current_world_errors']})
        schedules.append({'schedule':schedule['id'],'tasks':recorded})
    return {'passed':True,'goal_achieved':False,'counts':dict(counts),'schedules':schedules,
        'scope':'Owner-run observed-evidence/decision replay and finite private evaluation; not independent scientific replication.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    result=audit(Path.cwd());write(args.output,result);print(json.dumps(result['counts']))
