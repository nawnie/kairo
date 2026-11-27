"""Successful work does not end observation-driven model criticism."""
import json
import sys
from kairo_r11.model import Model
from kairo_r12.transfer import select_seeds
from kairo_r15.client import digest
from kairo_r18.feedback import FeedbackLearner
from kairo_r19.client import satisfies
from kairo_r22.file_client import run as task_run
from .challenges import proposals


def run(boot,call):
    protocol=boot['protocol'];policy=boot['policy']
    base=task_run({**boot,'policy':'retained_model','memory':None},call)
    call({'op':'task_checkpoint'})
    artifact=base['retained'];checks=[];mismatches=[];repair=None;validation=None
    queries=base['queries'];symbols=base['input_symbols'];model_status='not_challenged'
    word=[row['action'] for row in base['actions']]
    def query(value,purpose):
        nonlocal queries,symbols
        result=call({'op':'query','word':list(value),'purpose':purpose})['outputs']
        queries+=1;symbols+=len(value);return result
    if base['status']=='success' and artifact and artifact['model']:
        model=Model.from_dict(artifact['model'])
        generated=proposals(word,boot['alphabet'],policy,protocol['challenge_seed']+boot['ordinal'],
            protocol['challenge_queries'],protocol['action_budget'],artifact.get('access_words'))
        for proposal in generated:
            value=proposal['word'];observed=query(value,'challenge');predicted=list(model.run(value))
            mismatch=observed!=predicted
            checks.append({**proposal,'observed':observed,'predicted':predicted,'mismatch':mismatch})
            if mismatch:mismatches.append(value)
        if generated:model_status='not_refuted_by_challenges'
        if mismatches:
            model_status='refuted_repair_failed'
            donor={k:artifact[k] for k in ('access_words','distinguishing_suffixes')}
            donor.update(alphabet=artifact['model']['alphabet'],learning_sha256=digest(artifact))
            seeds=select_seeds({'donors':[donor]},boot['alphabet'],'learned_table',protocol['learning']['control_seed'])
            call({'op':'begin_acquisition'})
            learner=FeedbackLearner(boot['alphabet'],lambda w:query(w,'acquisition'),protocol['learning'],seeds,
                protocol['screening_query_budget'],mismatches)
            repair=learner.run();call({'op':'end_acquisition','queries':repair['queries'],'symbols':repair['input_symbols']})
            artifact=None
            if repair['model'] and repair['task_feedback']['all_consistent']:
                observed=query(word,'validation');predicted=list(Model.from_dict(repair['model']).run(word))
                accepted=observed==predicted and satisfies(boot['goal'],observed)
                validation={'word':word,'observed':observed,'predicted':predicted,'accepted':accepted}
                if accepted:artifact=repair;model_status='repaired_against_observed_feedback'
    return {'policy':policy,'status':base['status'],'base':base,'challenges':checks,'mismatching_words':mismatches,
        'repair':repair,'repair_validation':validation,'model_status':model_status,'retained':artifact,
        'queries':queries,'input_symbols':symbols,'actions':base['actions']}


if __name__=='__main__':
    boot=json.loads(sys.stdin.readline())
    def call(request):
        print(json.dumps(request),flush=True);return json.loads(sys.stdin.readline())
    print(json.dumps({'op':'result','result':run(boot,call)}),flush=True)
