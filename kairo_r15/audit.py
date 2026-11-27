"""Replay recorded observations and retained plans, independent of agent process."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from kairo_r11.model import Model
from kairo_r11.reference import execute, equivalence
from kairo_r11.benchmark import write
from .benchmark import oracle
from .client import digest
from .planner import plan


def audit(root):
    data=root/'datasets/r15';out=root/'results/r15'
    worlds=json.loads((data/'private_worlds.json').read_text())
    tasks=json.loads((data/'TASKS.json').read_text()); by_id={t['id']:t for t in tasks}
    initial=json.loads((out/'initial/LEARNING.json').read_text())
    assert equivalence(worlds[0]['model'],initial['model'])['equivalent']
    initial_model=Model.from_dict(initial['model']);initial_queries=initial_symbols=0
    for line in (out/'initial/QUERY_LOG.jsonl').read_text().splitlines():
        row=json.loads(line);actual=execute(worlds[0]['model'],row['word'])
        assert list(actual)==row['output'] and tuple(actual)==initial_model.run(row['word'])
        initial_queries+=1;initial_symbols+=len(row['word'])
    assert (initial_queries,initial_symbols)==(initial['queries'],initial['input_symbols'])
    total_steps=total_queries=total_symbols=restored=repairs=plans_checked=0
    for policy in ('open_loop','repair','cold','random'):
        base=out/policy;result=json.loads((base/'RESULT.json').read_text())
        events=json.loads((base/'EVENTS.json').read_text());summary=json.loads((base/'SUMMARY.json').read_text())
        epochs=result['epochs']; models={digest(initial):initial};parent=initial if policy=='repair' else None
        for epoch in epochs:
            assert digest(epoch['learning'])==epoch['learning_sha256']
            assert epoch['parent_sha256']==(digest(parent) if parent else None)
            models[epoch['learning_sha256']]=epoch['learning']; restored+=1
            model=Model.from_dict(epoch['learning']['model'])
            target=worlds[by_id[epoch['task']]['phase']]['model']
            assert equivalence(target,model.to_dict())['equivalent']
            if policy=='repair': parent=epoch['learning']
        if policy in ('open_loop','repair'):restored+=1
        if policy!='random': assert result['final_retained']==models[digest(result['final_retained'])]
        query_meters=defaultdict(lambda:[0,0]);query_rows=0;query_symbols=0
        for line in (base/'QUERY_LOG.jsonl').read_text().splitlines():
            row=json.loads(line); target=worlds[by_id[row['task']]['phase']]['model']
            assert list(execute(target,row['word']))==row['output']
            epoch=epochs[row['acquisition']-1];assert epoch['task']==row['task']
            assert Model.from_dict(epoch['learning']['model']).run(row['word'])==tuple(row['output'])
            query_meters[row['acquisition']][0]+=1;query_meters[row['acquisition']][1]+=len(row['word'])
            query_rows+=1;query_symbols+=len(row['word'])
        for epoch in epochs:
            assert query_meters[epoch['acquisition']]==[epoch['learning']['queries'],epoch['learning']['input_symbols']]
        assert (query_rows,query_symbols)==(summary['queries'],summary['input_symbols'])
        total_queries+=query_rows;total_symbols+=query_symbols
        current=None;task_index=0;episode=None;state=None;progress=0;violation=False;action_index=0;attempt_start=0
        acquired=None;needs_reset=False;plan_index=0;pred_state=0;plan_position=0;active_model=None;expected_plan=None
        successes=violations=abstentions=steps=mismatches=0;epoch_index=0;last_action=None
        retained=initial if policy in ('open_loop','repair') else None
        for event in events:
            req=event['request'];res=event['response'];op=req['op']
            if op=='start_task':
                current=tasks[task_index];episode=result['episodes'][task_index];task_index+=1
                assert req['task']==current['id']==episode['task']
                target=worlds[current['phase']]['model'];state=target['initial']
                progress=0;violation=False;action_index=0;attempt_start=0;plan_index=0;plan_position=0;pred_state=0;expected_plan=None
            else: assert req['task']==current['id']
            if op=='begin_acquisition':
                assert not needs_reset and acquired is None
                epoch=epochs[epoch_index];epoch_index+=1
                assert epoch['task']==current['id'] and epoch['acquisition']==res['acquisition']
                if policy=='repair':
                    assert last_action and last_action['output']!=last_action['predicted']
                    assert epoch['reason']=={'type':'prediction_mismatch','action_index':action_index,**last_action}
                    repairs+=1
                else: assert policy=='cold' and action_index==0
                acquired=epoch['learning']
            elif op=='end_acquisition':
                assert acquired and (req['queries'],req['symbols'])==(acquired['queries'],acquired['input_symbols'])
                retained=acquired;acquired=None;needs_reset=True
            elif op=='restart':
                assert needs_reset and not violation
                state=target['initial'];progress=0;attempt_start=action_index;needs_reset=False
                expected_plan=None;pred_state=0;plan_position=0
            elif op=='step':
                assert not needs_reset and acquired is None and not violation and action_index<40
                assert progress<len(current['goal']['require'])
                if policy!='random':
                    if expected_plan is None:
                        stored=episode['plans'][plan_index];plan_index+=1
                        assert stored['learning_sha256']==digest(retained)
                        active_model=Model.from_dict(retained['model'])
                        expected_plan=plan(active_model,current['goal'],40-attempt_start)
                        assert stored['actions']==expected_plan and expected_plan is not None
                        plans_checked+=1
                    assert req['action']==expected_plan[plan_position];plan_position+=1
                    pred_state,predicted=active_model.transitions[pred_state][active_model.alphabet.index(req['action'])]
                else: predicted=None
                state,actual=target['transitions'][state][req['action']]
                assert res=={'output':actual}
                goal=current['goal'];violation=actual in goal['forbid']
                if not violation and actual==goal['require'][progress]:progress+=1
                last_action={'action':req['action'],'output':actual,'predicted':predicted,'progress':progress}
                assert last_action==episode['actions'][action_index]
                action_index+=1;steps+=1;mismatches+=int(predicted is not None and predicted!=actual)
            elif op=='end_task':
                assert episode['final_progress']==progress and len(episode['actions'])==action_index
                success=progress==len(current['goal']['require']);status=episode['status'];assert status==req['status']
                assert (status=='success')==success and (status=='violation')==violation
                if status=='model_conditional_abstention':
                    stored=episode['plans'][plan_index];plan_index+=1
                    assert stored['learning_sha256']==digest(retained)
                    assert stored['actions'] is None and plan(Model.from_dict(retained['model']),current['goal'],40-action_index) is None
                    assert oracle(target,current['goal']) is None
                    plans_checked+=1;abstentions+=1
                assert plan_index==len(episode['plans'])
                assert episode['retained_sha256']==(digest(retained) if retained else None)
                successes+=success;violations+=violation
        assert task_index==18 and epoch_index==len(epochs)
        assert (successes,violations,abstentions,steps,mismatches)==tuple(summary[k] for k in ('successes','violations','abstentions','execution_actions','prediction_mismatches'))
        assert summary['end_to_end_queries']==summary['queries']+summary['initial_queries_charged']
        assert summary['end_to_end_input_symbols']==summary['input_symbols']+summary['initial_symbols_charged']
        total_steps+=steps
    return {'passed':True,'tasks_audited':72,'execution_actions_replayed':total_steps,
        'physical_queries_replayed':total_queries+initial_queries,'physical_query_symbols_replayed':total_symbols+initial_symbols,
        'restored_model_instances':restored,'repair_lineages_checked':repairs,'retained_plans_replayed':plans_checked,
        'scope':'fresh process checkpoint replay and deterministic trace audit; no independent scientific replication',
        'goal_achieved':False}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();value=audit(Path.cwd());write(args.output,value);print(json.dumps(value,indent=2))
