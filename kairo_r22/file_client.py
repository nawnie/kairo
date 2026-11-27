"""Generic Mealy acquisition, goal planning and evidence reuse; no CSV tool code."""
import json
import sys
from kairo_r11.model import Model
from kairo_r12.transfer import select_seeds
from kairo_r15.client import digest
from kairo_r15.planner import plan,advance
from kairo_r18.feedback import FeedbackLearner
from kairo_r19.client import satisfies
from .evidence import EvidenceLedger


def run(boot,call):
    policy=boot['policy'];protocol=boot['protocol'];goal=boot['goal'];artifact=boot.get('retained') if policy!='cold_model' else None
    ledger=EvidenceLedger(None,boot.get('memory')) if policy=='evidence_first' else None
    decisions=[];cache={};queries=symbols=0;learning=None;seeds=None;selected=None;source=None;failure=None
    word_exec=[];outputs_exec=[]
    def query(word,purpose):
        nonlocal queries,symbols
        key=tuple(word)
        if purpose!='acquisition' and key in cache:return cache[key]
        observed=call({'op':'query','word':list(word),'purpose':purpose})['outputs']
        queries+=1;symbols+=len(word)
        if ledger:ledger.observe(word,observed,'query','current_task')
        if purpose!='acquisition':cache[key]=observed
        return observed
    def validate(word,kind,proposal=None):
        observed=query(word,'validation');accepted=satisfies(goal,observed)
        decisions.append({'kind':kind,'word':word,'observed':observed,'accepted':accepted,'proposal':proposal})
        return accepted,observed
    if ledger:
        for proposal in ledger.candidates(goal,protocol['action_budget'])[:protocol['archive_attempts']]:
            accepted,observed=validate(proposal['word'],'archive',proposal)
            if accepted:selected=proposal['word'];source='archive';break
            failure=proposal['word']
    if selected is None and artifact and artifact['model']:
        word=plan(Model.from_dict(artifact['model']),goal,protocol['action_budget'])
        if word is not None:
            accepted,observed=validate(word,'retained_model')
            if accepted:selected=word;source='retained_model'
            else:failure=word
    if selected is None:
        seeds={'policy':'cold','access_words':[],'suffixes':[]}
        if artifact and artifact['model']:
            donor={k:artifact[k] for k in ('access_words','distinguishing_suffixes')}
            donor.update(alphabet=artifact['model']['alphabet'],learning_sha256=digest(artifact))
            seeds=select_seeds({'donors':[donor]},boot['alphabet'],'learned_table',protocol['learning']['control_seed'])
        call({'op':'begin_acquisition'})
        learner=FeedbackLearner(boot['alphabet'],lambda w:query(w,'acquisition'),protocol['learning'],seeds,
            protocol['screening_query_budget'],[failure] if failure else [])
        learning=learner.run();call({'op':'end_acquisition','queries':learning['queries'],'symbols':learning['input_symbols']})
        artifact=learning
        if artifact['model']:
            word=plan(Model.from_dict(artifact['model']),goal,protocol['action_budget'])
            if word is not None:
                accepted,observed=validate(word,'learned_model')
                if accepted:selected=word;source='learned_model'
    actions=[];progress=0;status='conditional_abstention'
    if selected is not None:
        call({'op':'restart'});status='plan_failed'
        for action in selected:
            output=call({'op':'step','action':action})['output'];word_exec.append(action);outputs_exec.append(output)
            if ledger:ledger.observe(word_exec,outputs_exec,'execution_prefix','current_task')
            progress,bad=advance(goal,progress,output);actions.append({'action':action,'output':output,'progress':progress})
            if bad or progress==len(goal['require']):status='violation' if bad else 'success';break
    return {'policy':policy,'status':status,'source':source,'decisions':decisions,'queries':queries,'input_symbols':symbols,
        'learning':learning,'seeds':seeds,'retained':artifact,'memory':ledger.to_dict() if ledger else None,
        'actions':actions,'final_progress':progress}


if __name__=='__main__':
    boot=json.loads(sys.stdin.readline())
    def call(request):
        print(json.dumps(request),flush=True);return json.loads(sys.stdin.readline())
    print(json.dumps({'op':'result','result':run(boot,call)}),flush=True)
