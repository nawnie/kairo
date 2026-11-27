"""Supplemental empty-macro control; preserves the primary frozen evaluation."""
import argparse
import hashlib
import json
from pathlib import Path

from kairo_r7.benchmark import check_frozen,records_from
from kairo_r7.freeze import step,write
from .benchmark import active_case


def run(data,primary,output):
    check_frozen(data)
    public = json.loads((data/'public.json').read_text())
    truths = json.loads((data/'private_truth.json').read_text())
    protocol = json.loads((data/'PROTOCOL.json').read_text())
    before = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in primary.glob('*.json')}
    rows = []
    for row in public:
        records = records_from(row)
        state = (0,0,0,0)
        for exp,obs in records:
            actual,state = step(truths[row['dataset_id']],exp.to_dict(),state)
            assert obs==actual
        control = active_case(records,truths[row['dataset_id']],state,{},'learned',protocol['max_added_trials'])
        learned = json.loads((primary/(row['dataset_id']+'.json')).read_text())['policies']['learned']
        comparison = {'dataset_id':row['dataset_id'],'group':truths[row['dataset_id']]['group'],
                      'empty_macro_control':control,'learned_intervention_cost':learned['intervention_cost'],
                      'cost_delta_learned_minus_control':learned['intervention_cost']-control['intervention_cost'],
                      'trial_delta_learned_minus_control':learned['added_trials']-control['added_trials'],
                      'different_action_trace':[t['experiment'] for t in control['trace']]!=[t['experiment'] for t in learned['trace']]}
        write(output/(row['dataset_id']+'.json'),comparison)
        rows.append(comparison)
        print(row['dataset_id'],'macro cost delta',comparison['cost_delta_learned_minus_control'],flush=True)
    assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in primary.glob('*.json')}
    summary = {'scope':'Supplemental ablation added after primary results began; same complexity prior, macro removed',
               'worlds':len(rows),'primary_outputs_unchanged':True,
               'cost_wins':sum(r['cost_delta_learned_minus_control']<0 for r in rows),
               'cost_losses':sum(r['cost_delta_learned_minus_control']>0 for r in rows),
               'different_action_traces':sum(r['different_action_trace'] for r in rows),
               'empty_macro_total_cost':sum(r['empty_macro_control']['intervention_cost'] for r in rows),
               'learned_macro_total_cost':sum(r['learned_intervention_cost'] for r in rows),
               'empty_macro_total_trials':sum(r['empty_macro_control']['added_trials'] for r in rows),
               'trial_delta_learned_minus_control':sum(r['trial_delta_learned_minus_control'] for r in rows),
               'empty_macro_supported_correct':sum(r['empty_macro_control']['supported_correct'] for r in rows),
               'empty_macro_false_supported':sum(r['empty_macro_control']['false_supported'] for r in rows),
               'empty_macro_unresolved':sum(r['empty_macro_control']['unresolved'] for r in rows),
               'per_world_deltas':[{k:r[k] for k in ('dataset_id','cost_delta_learned_minus_control','trial_delta_learned_minus_control','different_action_trace')} for r in rows]}
    write(output/'SUMMARY.json',summary)
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--primary',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    run(args.data,args.primary,args.output)
