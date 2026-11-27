"""Serialized observed evidence proposes words; current validation gates trust."""
import copy
import json
import sys
from kairo_r15.planner import advance
from kairo_r19.client import satisfies
from kairo_r20.client import run as run_hybrid
from .evidence import Ledger


def run(boot,call):
    policy=boot['policy'];goal=boot['goal'];protocol=boot['protocol'];task=boot['task']
    memory=policy!='stateless_hybrid';ledger=Ledger(boot['macro']['macro'],boot.get('memory')) if memory else None
    prior_records=len(ledger.records) if ledger else 0;prior_epoch=ledger.epoch if ledger else 0
    queries=symbols=0;execution_word=[];execution_outputs=[];attempts=[];actions=[];fallback=None
    selected=None;selected_observed=None;status='conditional_abstention';progress=0;source=None
    def observed_call(request):
        nonlocal queries,symbols
        response=call(request);op=request['op']
        if op=='query':
            queries+=1;symbols+=len(request['word'])
            if ledger:ledger.observe(request['word'],response['outputs'],'query',task)
        elif op=='restart':execution_word.clear();execution_outputs.clear()
        elif op=='step':
            execution_word.append(request['action']);execution_outputs.append(response['output'])
            if ledger:ledger.observe(execution_word,execution_outputs,'execution_prefix',task)
        return response
    proposals=ledger.candidates(goal,protocol['action_budget']) if ledger else []
    if proposals:
        if policy=='unchecked_memory':
            proposal=proposals[0];selected=proposal['word'];selected_observed=proposal['outputs'];source='unchecked_archive'
            attempts.append({'proposal':proposal,'validated':False,'observed':None,'accepted_on_historical_labels':True})
        else:
            for proposal in proposals[:protocol['archive_attempts']]:
                observed=observed_call({'op':'query','word':proposal['word'],'purpose':'archive_validation'})['outputs']
                accepted=satisfies(goal,observed)
                attempts.append({'proposal':proposal,'validated':True,'observed':observed,'accepted':accepted})
                if accepted:selected=proposal['word'];selected_observed=observed;source='validated_archive';break
    if selected is not None:
        observed_call({'op':'restart'});status='plan_failed'
        for action in selected:
            output=observed_call({'op':'step','action':action})['output']
            progress,violation=advance(goal,progress,output);actions.append({'action':action,'output':output,'progress':progress})
            if violation or progress==len(goal['require']):status='violation' if violation else 'success';break
    else:
        remaining=copy.deepcopy(protocol)
        remaining['local']['query_budget']-=queries;remaining['local']['symbol_budget']-=symbols
        fallback=run_hybrid({'alphabet':boot['alphabet'],'goal':goal,'protocol':remaining,'retained':boot['retained'],
            'macro':boot['macro'],'policy':'hybrid'},observed_call)
        actions=fallback['actions'];status=fallback['status'];progress=fallback['final_progress'];source='hybrid_fallback'
        if ledger and fallback['macro']:
            ledger.register(fallback['macro']['hypothesis'],{'task':task,'kind':'R20_macro_profile'})
    return {'policy':policy,'task':task,'status':status,'actions':actions,'final_progress':progress,'source':source,
        'queries':queries,'input_symbols':symbols,'archive_candidates':proposals,'archive_attempts':attempts,
        'archive_predicted_outputs':selected_observed,'fallback':fallback,
        'memory':ledger.to_dict() if ledger else None,'prior_record_count':prior_records,
        'new_epoch_conflicts':ledger.epoch-prior_epoch if ledger else 0,
        'actual_reset_execution_outputs':execution_outputs}


def main():
    boot=json.loads(sys.stdin.readline())
    def call(request):
        print(json.dumps(request),flush=True);return json.loads(sys.stdin.readline())
    result=run(boot,call);print(json.dumps({'op':'result','result':result}),flush=True)


if __name__=='__main__':main()
