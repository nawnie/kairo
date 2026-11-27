"""Aggregate measured fresh and historical costs without conflating scopes."""
from collections import defaultdict
import json
from pathlib import Path
from kairo_r11.benchmark import write


def main():
    root=Path.cwd();totals=defaultdict(lambda:defaultdict(int));cases=[]
    for world in json.loads((root/'datasets/r19/private_worlds.json').read_text()):
        summary=json.loads((root/'results/r19'/world['id']/'SUMMARY.json').read_text());cases.append(summary)
        for row in summary['policies']:
            out=totals[row['policy']]
            out['tasks']+=1;out['feasible_tasks']+=row['feasible'];out['successes']+=row['status']=='success'
            out['conditional_abstentions']+='abstention' in row['status'];out['violations']+=row['status']=='violation'
            for key in ('fresh_queries','fresh_input_symbols','execution_actions','query_resets','task_resets','execution_restarts',
                        'wrong_conditional_profile','intervention_refuted','acquisitions','nonexact_acquired_models'):
                out[key]+=row.get(key,0)
    history=json.loads((root/'datasets/r19/HISTORICAL_COSTS.json').read_text())
    for policy,row in totals.items():
        historical=history['model_feedback' if policy=='model_feedback' else 'macro']
        row['historical_queries']=historical['queries'];row['historical_input_symbols']=historical['input_symbols']
        row['history_plus_fresh_queries']=historical['queries']+row['fresh_queries']
        row['history_plus_fresh_input_symbols']=historical['input_symbols']+row['fresh_input_symbols']
    baseline=totals['model_feedback'];comparisons={}
    for policy in ('adaptive_macro','sweep_macro'):
        row=totals[policy]
        comparisons[policy]={key:100*(baseline[key]-row[key])/baseline[key]
            for key in ('fresh_queries','fresh_input_symbols','history_plus_fresh_queries','history_plus_fresh_input_symbols')}
    result={'goal_achieved':False,'policies':dict(totals),'percent_reductions_vs_reference':comparisons,
        'scope':'Nine authored variants, one supplied goal and macro grammar; unequal prediction scope.',
        'historical_cost_charged_once_per_policy_presentation':True,
        'fresh_work_total':{key:sum(row[key] for row in totals.values()) for key in ('fresh_queries','fresh_input_symbols','execution_actions','task_resets','execution_restarts')}}
    write(root/'verification/R19_COMPARISON.json',result);print(json.dumps(result,indent=2))


if __name__=='__main__':main()
