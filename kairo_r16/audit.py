"""Audit actual observations, policy decisions and persisted history."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import random
from kairo_r11.benchmark import write
from kairo_r11.model import Model
from kairo_r11.reference import execute,equivalence
from kairo_r15.benchmark import oracle
from kairo_r15.client import digest
from kairo_r15.planner import plan
from .history import History


def audit(root,case_id):
    data=root/'datasets/r16';out=root/'results/r16'/case_id
    case=next(c for c in json.loads((data/'CASES.json').read_text()) if c['id']==case_id)
    tasks=case['tasks'];by_id={t['id']:t for t in tasks}
    worlds=json.loads((data/'private_worlds.json').read_text());protocol=json.loads((data/'PROTOCOL.json').read_text())
    initial=json.loads((data/'INITIAL_LEARNING.json').read_text())
    totals=defaultdict(int)
    for policy in protocol['policies']:
        base=out/policy;result=json.loads((base/'RESULT.json').read_text());summary=json.loads((base/'SUMMARY.json').read_text())
        events=json.loads((base/'EVENTS.json').read_text());epochs=result['epochs']
        history=History(protocol['history_limit']);retained=initial if policy!='cold' else None;history.add(retained)
        models={digest(initial):Model.from_dict(initial['model'])}
        meters=defaultdict(lambda:[0,0]);restored={}
        for epoch in epochs:
            assert digest(epoch['learning'])==epoch['learning_sha256']
            restored[epoch['acquisition']]=Model.from_dict(epoch['learning']['model'])
            models[epoch['learning_sha256']]=restored[epoch['acquisition']]
            target=worlds[by_id[epoch['task']]['phase']]['model']
            assert equivalence(target,epoch['learning']['model'])['equivalent']
        with (base/'QUERY_LOG.jsonl').open() as stream:
            for line in stream:
                row=json.loads(line);epoch=epochs[row['acquisition']-1];assert epoch['task']==row['task']
                target=worlds[by_id[row['task']]['phase']]['model']
                assert list(execute(target,row['word']))==row['output']
                assert restored[row['acquisition']].run(row['word'])==tuple(row['output'])
                meters[row['acquisition']][0]+=1;meters[row['acquisition']][1]+=len(row['word'])
        for epoch in epochs:
            assert meters[epoch['acquisition']]==[epoch['learning']['queries'],epoch['learning']['input_symbols']]
        assert sum(v[0] for v in meters.values())==summary['queries']
        assert sum(v[1] for v in meters.values())==summary['input_symbols']
        rng=random.Random(case['random_seed']);task_index=epoch_index=0;pending=None;needs_reset=False
        counts=defaultdict(int)
        for event in events:
            req=event['request'];res=event['response'];op=req['op']
            if op=='start_task':
                task=tasks[task_index];episode=result['episodes'][task_index];task_index+=1
                assert req['task']==task['id']==episode['task']
                target=worlds[task['phase']]['model'];goal=task['goal'];state=target['initial']
                action_index=progress=plan_index=challenge_index=batch_index=0
                pred_state=0;plan_position=0;plan_ready=False;expected_plan=None
                last_action=last_challenge=None;violation=False;task_acquisitions=0;proposals=None;proposal_index=0
            else:assert req['task']==task['id']

            # Consume the plan which precedes execution, a challenge, or abstention.
            if op in ('step','challenge_query','end_task') and not plan_ready:
                model=models[digest(retained)]
                expected_plan=plan(model,goal,protocol['action_budget']-action_index)
                stored=episode['plans'][plan_index];plan_index+=1
                assert stored=={'learning_sha256':digest(retained),'actions':expected_plan}
                plan_ready=True;pred_state=0;plan_position=0;counts['plans']+=1
            if op=='begin_acquisition':
                assert pending is None and task_acquisitions<1
                pending=epochs[epoch_index];epoch_index+=1;task_acquisitions+=1
                assert pending['task']==task['id'] and pending['acquisition']==res['acquisition']
                assert pending['parent_sha256']==(digest(retained) if policy!='cold' else None)
                if policy=='cold':assert pending['reason']=={'type':'cold'} and action_index==0
                elif last_challenge is not None and last_challenge['observed']!=last_challenge['predicted']:
                    assert pending['reason']=={'type':'challenge_mismatch',**last_challenge}
                    counts['challenge_repairs']+=1
                else:
                    assert last_action is not None and last_action['output']!=last_action['predicted']
                    assert pending['reason']=={'type':'prediction_mismatch','action_index':action_index,**last_action}
            elif op=='end_acquisition':
                assert pending and (req['queries'],req['symbols'])==(pending['learning']['queries'],pending['learning']['input_symbols'])
                retained=pending['learning'];history.add(retained);pending=None;needs_reset=True;plan_ready=False
            elif op=='challenge_query':
                assert policy in ('history','random_shapes') and expected_plan is None and task_acquisitions==0
                if proposals is None:
                    proposals=history.candidates(retained,goal,40-action_index)
                    batch=episode['challenge_batches'][batch_index];batch_index+=1
                    assert batch=={'current_learning_hash':digest(retained),'history_hashes':history.hashes(),'proposals':proposals}
                    counts['history_batches']+=1
                proposal=proposals[proposal_index];proposal_index+=1;word=proposal['word']
                if policy=='random_shapes':word=[rng.choice(model.alphabet) for _ in word]
                predicted=list(model.run(word));observed=list(execute(target,word))
                assert req['word']==word and req['predicted']==predicted and res=={'output':observed}
                record={'proposed':proposal,'word':word,'predicted':predicted,'observed':observed,
                    'current_learning_hash':digest(retained),'challenge_index':challenge_index+1}
                assert episode['challenges'][challenge_index]==record
                challenge_index+=1;last_challenge=record;needs_reset=True
                counts['challenge_queries']+=1;counts['challenge_input_symbols']+=len(word)
                counts['challenge_mismatches']+=int(predicted!=observed)
            elif op=='restart':
                assert needs_reset and not violation and pending is None
                state=target['initial'];progress=0;needs_reset=False
            elif op=='step':
                assert not needs_reset and pending is None and not violation and action_index<40
                assert expected_plan is not None and req['action']==expected_plan[plan_position];plan_position+=1
                pred_state,predicted=model.transitions[pred_state][model.alphabet.index(req['action'])]
                state,actual=target['transitions'][state][req['action']];assert res=={'output':actual}
                violation=actual in goal['forbid']
                assert progress<len(goal['require'])
                if not violation and actual==goal['require'][progress]:progress+=1
                last_action={'action':req['action'],'output':actual,'predicted':predicted,'progress':progress}
                assert episode['actions'][action_index]==last_action;action_index+=1
                counts['prediction_mismatches']+=int(predicted!=actual);counts['execution_actions']+=1
            elif op=='end_task':
                assert not needs_reset and pending is None
                assert action_index==len(episode['actions']) and plan_index==len(episode['plans'])
                assert challenge_index==len(episode['challenges']) and progress==episode['final_progress']
                assert episode['history_hashes']==history.hashes() and episode['retained_sha256']==digest(retained)
                success=progress==len(goal['require']);status=episode['status'];assert status==req['status']
                assert success==(status=='success') and violation==(status=='violation')
                if status=='model_conditional_abstention':
                    assert expected_plan is None
                    if policy in ('history','random_shapes') and task_acquisitions==0 and proposals is None:
                        assert history.candidates(retained,goal,40-action_index)==[]
                        assert episode['challenge_batches'][batch_index]=={'current_learning_hash':digest(retained),'history_hashes':history.hashes(),'proposals':[]}
                        batch_index+=1;counts['history_batches']+=1
                    counts['abstentions']+=1;counts['false_abstentions']+=int(oracle(target,goal) is not None)
                assert batch_index==len(episode['challenge_batches'])
                counts['successes']+=int(success);counts['violations']+=int(violation)
        assert task_index==48 and epoch_index==len(epochs)
        assert result['final_retained']==retained and result['final_history_hashes']==history.hashes()
        for key in ('successes','violations','abstentions','false_abstentions','execution_actions','prediction_mismatches',
                    'challenge_queries','challenge_input_symbols','challenge_mismatches'):
            assert counts[key]==summary[key],(case_id,policy,key,counts[key],summary[key])
        assert summary['end_to_end_queries']==summary['queries']+summary['challenge_queries']+summary['initial_queries_charged']
        assert summary['end_to_end_input_symbols']==summary['input_symbols']+summary['challenge_input_symbols']+summary['initial_symbols_charged']
        for key,value in counts.items():totals[key]+=value
        totals['physical_acquisition_queries']+=summary['queries'];totals['physical_acquisition_symbols']+=summary['input_symbols']
        totals['models_restored']+=len(epochs)+int(policy!='cold');totals['tasks']+=task_index
    return {'case':case_id,'passed':True,'counts':dict(totals),'goal_achieved':False,
        'scope':'deterministic fresh-process history, model, action and query replay; not independent replication'}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--case',required=True);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();value=audit(Path.cwd(),args.case);write(args.output,value);print(json.dumps(value,indent=2))
