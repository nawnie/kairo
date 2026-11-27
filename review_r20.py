from collections import defaultdict
import json
from pathlib import Path
from kairo_r11.benchmark import write


def main():
    root=Path.cwd();totals=defaultdict(lambda:defaultdict(int));groups=defaultdict(lambda:defaultdict(lambda:defaultdict(int)))
    choices=defaultdict(lambda:defaultdict(int));wins=[];losses=[];known_contradictions=[]
    for path in sorted((root/'results/r20').glob('*/SUMMARY.json')):
        case=json.loads(path.read_text());policies={p['policy']:p for p in case['policies']}
        for policy,row in policies.items():
            for destination in (totals[policy],groups[case['group']][policy]):
                destination['tasks']+=1;destination['feasible']+=row['feasible'];destination['successes']+=row['status']=='success'
                destination['abstentions']+=row['status']=='conditional_abstention';destination['violations']+=row['status']=='violation'
                for key in ('fresh_queries','fresh_input_symbols','local_queries','local_symbols','acquisition_queries','acquisition_symbols',
                            'execution_actions','task_resets','failed_validations','wrong_macro_profile','nonexact_acquired_model','feedback_rejected','insertions_tested','acquisitions'):
                    destination[key]+=row[key]
            choices[policy][row['selected_source'] or 'none']+=1
        hybrid,edit=policies['hybrid'],policies['model_edit']
        detail=json.loads((path.parent/'hybrid/RESULT.json').read_text())
        macro=detail['macro']
        if macro and macro['hypothesis']['status']=='conditional_monotonic':
            from kairo_r19.client import raw
            contents=json.loads((root/'datasets/r20/MACRO.json').read_text())['macro']
            goal=json.loads((path.parent/'hybrid/BOOTSTRAP.json').read_text())['goal']
            n=len(goal['require'])-2;threshold=macro['hypothesis']['threshold']
            if (threshold is None or n<threshold) and any(v['word']==raw(contents,n) and not v['accepted'] for v in macro['validations']):
                known_contradictions.append({'case':case['case'],'observed_failed_count':n,
                    'scope':'Profile was not refitted after the raw-goal validation contradicted it.'})
        if hybrid['status']=='success' and edit['status']!='success':wins.append(case['case'])
        if hybrid['fresh_queries']>edit['fresh_queries']:losses.append({'case':case['case'],'extra_queries':hybrid['fresh_queries']-edit['fresh_queries']})
    history=json.loads((root/'datasets/r20/HISTORICAL_COSTS.json').read_text())
    for policy,row in totals.items():
        prior=history['macro' if policy=='hybrid' else 'model_feedback']
        row['historical_queries']=prior['queries'];row['historical_input_symbols']=prior['input_symbols']
        row['history_plus_fresh_queries']=prior['queries']+row['fresh_queries']
        row['history_plus_fresh_symbols']=prior['input_symbols']+row['fresh_input_symbols']
    old=json.loads((root/'verification/R19_COMPARISON.json').read_text())['policies']['model_feedback']
    reused=groups['r19_reused']['model_preflight']
    result={'goal_achieved':False,'policies':dict(totals),'groups':{g:dict(rows) for g,rows in groups.items()},
        'selected_sources':{p:dict(v) for p,v in choices.items()},'hybrid_additional_completions_vs_edit':wins,
        'hybrid_query_regressions_vs_edit':losses,
        'known_macro_profile_contradictions':known_contradictions,
        'preflight_control_reused_cases':{'r19_reference_successes':old['successes'],'r20_preflight_successes':reused['successes'],
            'r19_reference_fresh_queries':old['fresh_queries'],'r20_preflight_fresh_queries':reused['fresh_queries'],
            'interpretation':'R19 completion gap disappears when reference validates before spending task actions. This is not original-policy byte parity.'},
        'physical_primary_total':{key:sum(row[key] for row in totals.values()) for key in ('fresh_queries','fresh_input_symbols','execution_actions','task_resets')},
        'historical_accounting':'Once per 25-case policy presentation; hybrid history includes retained-model history, do not double charge.',
        'scope':'Learned proposal contents integrated by a supplied validation/profile/insertion controller, not autonomous grammar invention.'}
    write(root/'verification/R20_COMPARISON.json',result)
    print(json.dumps({k:result[k] for k in ('policies','selected_sources','hybrid_additional_completions_vs_edit','hybrid_query_regressions_vs_edit','physical_primary_total','preflight_control_reused_cases')},indent=2))


if __name__=='__main__':main()
