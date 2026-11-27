"""Integrate learned proposals through observed goal validation."""
import json
import sys
from kairo_r11.learn import BudgetExceeded
from kairo_r11.model import Model
from kairo_r12.transfer import select_seeds
from kairo_r15.client import digest
from kairo_r15.planner import plan,advance
from kairo_r18.feedback import FeedbackLearner
from kairo_r19.client import run as run_macro,satisfies


def insertions(word,outputs,goal,alphabet):
    preferred=[i+1 for i,o in enumerate(outputs) if o in goal['require']]
    positions=list(dict.fromkeys(preferred+list(range(len(word)+1))))
    seen=set()
    for position in positions:
        for action in sorted(alphabet):
            candidate=word[:position]+[action]+word[position:];key=tuple(candidate)
            if key in seen:continue
            seen.add(key)
            yield candidate,{'position':position,'action':action,'parent_word':word}


def run(boot,call):
    policy=boot['policy'];protocol=boot['protocol'];goal=boot['goal'];initial=boot['retained']
    limits=protocol['local'];cache={};queries=symbols=0;trace=[];validations=[];proposals=[]
    selected=None;selected_source=None;selected_edit=None;macro_record=None;learning=None;seeds=None
    failure=None;stop='no_validated_proposal';macro_failed=None
    def ask(word,purpose):
        nonlocal queries,symbols
        key=tuple(word)
        if key not in cache:
            if len(word)>limits['word_limit'] or queries>=limits['query_budget'] or symbols+len(word)>limits['symbol_budget']:
                raise BudgetExceeded()
            observed=call({'op':'query','word':list(word),'purpose':purpose})['outputs']
            assert len(observed)==len(word)
            cache[key]=observed;queries+=1;symbols+=len(word)
            trace.append({'word':list(word),'outputs':observed,'purpose':purpose})
        return cache[key]
    def validate(word,source,edit=None):
        observed=ask(word,source);accepted=satisfies(goal,observed)
        validations.append({'word':word,'outputs':observed,'source':source,'accepted':accepted,'edit':edit})
        return accepted,observed
    word=plan(Model.from_dict(initial['model']),goal,protocol['action_budget'])
    proposals.append({'source':'retained_model','artifact_sha256':digest(initial),'word':word})
    if word is not None:
        accepted,observed=validate(word,'retained_model')
        if accepted:selected=word;selected_source='retained_model'
        else:failure={'word':word,'outputs':observed}
    if selected is None and policy=='model_preflight':
        donor={k:initial[k] for k in ('access_words','distinguishing_suffixes')}
        donor.update(alphabet=initial['model']['alphabet'],learning_sha256=digest(initial))
        seeds=select_seeds({'donors':[donor]},boot['alphabet'],'learned_table',protocol['learning']['control_seed'])
        call({'op':'begin_acquisition'})
        learner=FeedbackLearner(boot['alphabet'],lambda word:call({'op':'learn_query','word':list(word)})['outputs'],
            protocol['learning'],seeds,protocol['screening_query_budget'],[failure['word']] if failure else [])
        learning=learner.run()
        call({'op':'end_acquisition','queries':learning['queries'],'input_symbols':learning['input_symbols']})
        if learning['model'] is not None:
            word=plan(Model.from_dict(learning['model']),goal,protocol['action_budget'])
            proposals.append({'source':'reacquired_model','artifact_sha256':digest(learning),'word':word})
            if word is not None:
                accepted,_=validate(word,'reacquired_model')
                if accepted:selected=word;selected_source='reacquired_model'
        else:stop='feedback_rejected_no_model'
    if selected is None and policy=='hybrid':
        prefix_cache={};adapter_word=[]
        def adapter(request):
            op=request['op']
            if op=='query':
                outputs=ask(request['word'],'macro:'+request['purpose'])
                for i in range(len(outputs)+1):prefix_cache[tuple(request['word'][:i])]=outputs[:i]
                return {'outputs':outputs}
            if op=='restart':adapter_word.clear();return {'reset':True}
            assert op=='step'
            adapter_word.append(request['action'])
            # This replays a previously observed query prefix for the adapter.
            # It is not an actual task step; only the outer executor can act.
            return {'output':prefix_cache[tuple(adapter_word)][-1]}
        try:
            adapted=run_macro({'macro':boot['macro'],'goal':goal,'protocol':protocol,'policy':'adaptive_macro'},adapter)
            macro_record={k:adapted[k] for k in ('samples','hypothesis','validations','queries','input_symbols')}
            macro_record.update(adapter_status=adapted['status'],actual_task_steps=0,
                adapter_actions_replayed_from_queries=True)
            for v in adapted['validations']:
                validations.append({**v,'source':'macro','edit':None})
            if adapted['status']=='success':
                selected=[a['action'] for a in adapted['actions']];selected_source='macro'
                assert satisfies(goal,ask(selected,'macro_selected'))
            elif adapted['validations']:
                last=adapted['validations'][-1];macro_failed={'word':last['word'],'outputs':last['outputs']}
        except BudgetExceeded:stop='query_budget_exhausted'
    if selected is None and policy in ('model_edit','hybrid'):
        parent=macro_failed or failure
        if parent:
            for candidate,edit in insertions(parent['word'],parent['outputs'],goal,boot['alphabet']):
                if len(candidate)>protocol['action_budget']:continue
                try:accepted,_=validate(candidate,'insertion',edit)
                except BudgetExceeded:stop='query_budget_exhausted';break
                if accepted:selected=candidate;selected_source='inserted_action';selected_edit=edit;break
            else:stop='single_insertion_space_exhausted'
    actions=[];progress=0;status='conditional_abstention'
    if selected is not None:
        call({'op':'restart'});status='incomplete'
        for action in selected:
            output=call({'op':'step','action':action})['output']
            progress,violation=advance(goal,progress,output)
            actions.append({'action':action,'output':output,'progress':progress})
            if violation or progress==len(goal['require']):status='violation' if violation else 'success';break
        stop='validated_execution'
    repair={'schema':'kairo.validated-task-plan.v1','goal':goal,'word':selected,
        'observed_execution':[a['output'] for a in actions],'source':selected_source,
        'edit':selected_edit,'scope':'one reset task in the current observed environment; no universal model claim'} if status=='success' else None
    return {'policy':policy,'status':status,'stop':stop,'proposals':proposals,'validations':validations,
        'initial_failure':failure,'macro':macro_record,'learning':learning,'seeds':seeds,
        'query_trace':trace,'queries':queries,'input_symbols':symbols,'actions':actions,
        'final_progress':progress,'selected_source':selected_source,'selected_edit':selected_edit,'repair_artifact':repair}


def main():
    boot=json.loads(sys.stdin.readline())
    def call(request):
        print(json.dumps(request),flush=True);return json.loads(sys.stdin.readline())
    result=run(boot,call);print(json.dumps({'op':'result','result':result}),flush=True)


if __name__=='__main__':main()
