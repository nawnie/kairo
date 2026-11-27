"""Case-held-out observed-outcome yield-head experiment.

Labels are produced by executing every frozen candidate and comparing the
observed output to the pre-challenge retained model. No evaluator model or
final artifact field enters the learner. All candidates are executed so that
the held-out ranking has no unknown-as-negative shortcut.
"""
from __future__ import annotations
import json, random, time
from pathlib import Path
from kairo_r11.model import Model
from kairo_r43.backend import FileWorkflow
from .yield_head import YieldHead
ROOT=Path(__file__).resolve().parents[1]; CASES=json.loads((ROOT/'datasets'/'r43'/'private_cases.json').read_text()); POOL=json.loads((ROOT/'datasets'/'r63_live'/'PROTOCOL.json').read_text())['candidate_pools']; PRIOR=ROOT/'results'/'r56_retry'/'targetpool_random'
def observed_labels(case,ordinal):
    result=json.loads((PRIOR/case['id']/'RESULT.json').read_text()); model=Model.from_dict(result['base']['retained']['model']); rows=[]
    from tempfile import TemporaryDirectory
    with TemporaryDirectory(prefix='n2-observed-') as d:
        backend=FileWorkflow(Path(d)/'actual',case); backend.reset()
        try:
            for candidate in POOL[str(ordinal)]:
                word=candidate['word']; backend.reset(); observed=[backend.step(action) for action in word]; rows.append((word,int(observed!=list(model.run(word)))))
        finally: backend.close()
    return rows
def run():
    started=time.perf_counter(); all_rows=[observed_labels(case,i) for i,case in enumerate(CASES)]; folds=[]
    for heldout in range(len(CASES)):
        train=[row for i,rows in enumerate(all_rows) if i!=heldout for row in rows]; test=all_rows[heldout]; head=YieldHead(sorted(CASES[heldout]['bindings'])); losses=head.fit(train); ranked=sorted(test,key=lambda row:(-head.score(row[0]),row[0])); positives=[i+1 for i,(_,label) in enumerate(ranked) if label]; rank=positives[0] if positives else None; random_ranks=[]
        for seed in range(100):
            order=list(test); random.Random(7301+seed+heldout*1000).shuffle(order); positives=[i+1 for i,(_,label) in enumerate(order) if label]; random_ranks.append(positives[0] if positives else None)
        finite=[x for x in random_ranks if x is not None]
        folds.append({'heldout_case':CASES[heldout]['id'],'train_cases':[CASES[i]['id'] for i in range(len(CASES)) if i!=heldout],'train_count':len(train),'heldout_count':len(test),'train_positive':sum(label for _,label in train),'heldout_positive':sum(label for _,label in test),'yield_head_first_positive_rank':rank,'random_mean_first_positive_rank':sum(finite)/len(finite) if finite else None,'random_trials':len(finite),'initial_loss':losses[0],'final_loss':losses[-1]})
    valid=[fold for fold in folds if fold['yield_head_first_positive_rank'] is not None and fold['random_mean_first_positive_rank'] is not None]
    return {'experiment':'N2-observed-outcome-yield-head','folds':folds,'mean_yield_head_rank':sum(f['yield_head_first_positive_rank'] for f in valid)/len(valid),'mean_random_rank':sum(f['random_mean_first_positive_rank'] for f in valid)/len(valid),'network':{'input_features':12,'hidden_units':8,'output_labels':2},'features':'canonical binding pattern plus bounded repetition statistics','labels_source':'executed candidate output compared with pre-challenge retained model','unexecuted_candidates_as_negative':False,'evaluator_truth_in_training':False,'proposal_only':True,'promotion_gate_passed':len(valid)==len(folds) and sum(f['yield_head_first_positive_rank'] for f in valid)/len(valid) < sum(f['random_mean_first_positive_rank'] for f in valid)/len(valid),'elapsed_seconds':time.perf_counter()-started}
if __name__=='__main__': print(json.dumps(run(),indent=2,sort_keys=True))
