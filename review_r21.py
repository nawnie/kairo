from collections import defaultdict
import json
from pathlib import Path
from kairo_r11.benchmark import write
from kairo_r21.evidence import Ledger


def main():
    root=Path.cwd();load=lambda p:json.loads(p.read_text());data=root/'datasets/r21'
    protocol=load(data/'PROTOCOL.json');macro=load(data/'MACRO.json')['macro'];totals=defaultdict(lambda:defaultdict(int))
    regressions=[];failures=[];legacy_errors=[];archive_sources=[]
    for schedule in load(data/'private_schedules.json'):
        rows={}
        for policy in protocol['policies']:
            summary=load(root/'results/r21'/schedule['id']/policy/'SUMMARY.json');rows[policy]=summary['tasks']
            for task in summary['tasks']:
                path=root/'results/r21'/schedule['id']/policy/task['task'];result=load(path/'RESULT.json')
                total=totals[policy];total['tasks']+=1;total['feasible']+=task['feasible']
                total['successes']+=task['status']=='success';total['failures']+=task['status']!='success'
                total['violations']+=task['status']=='violation'
                for key in ('queries','input_symbols','execution_actions','task_resets','archive_attempts','archive_validation_failures','stale_archive_proposals','new_epoch_conflicts','final_profile_errors'):total[key]+=task[key]
                total['archive_executions']+=result['source'] in ('validated_archive','unchecked_archive')
                total['fallbacks']+=result['source']=='hybrid_fallback'
                if task['status']!='success':failures.append({'schedule':schedule['id'],'policy':policy,'task':task['task'],'status':task['status']})
                fallback=result['fallback'];known=[]
                if fallback and fallback['macro'] and fallback['macro']['hypothesis']['status']=='conditional_monotonic':
                    h=fallback['macro']['hypothesis'];projector=Ledger(macro)
                    for trace in fallback['query_trace']:
                        n=projector.raw_count(trace['word'])
                        if n is not None and n<=32:
                            observed=trace['outputs'][-len(macro['suffix']):]==macro['suffix_outputs']
                            if observed!=(h['threshold'] is None or n<h['threshold']):known.append(n)
                    if known:legacy_errors.append({'schedule':schedule['id'],'policy':policy,'task':task['task'],'known_counts':sorted(set(known)),
                        'active_legacy_claim':policy=='stateless_hybrid'})
                total['legacy_profile_known_errors']+=bool(known)
                total['active_legacy_profile_known_errors']+=bool(known) and policy=='stateless_hybrid'
                if result['memory']:
                    current=result['memory']['epoch'];facts=result['memory']['profile']['observed']
                    for h in result['memory']['hypotheses']:
                        if h['epoch']==current and h['status']=='conditional_unrefuted':
                            assert all(v['value']==(h['claim']['threshold'] is None or int(n)<h['claim']['threshold']) for n,v in facts.items() if int(n)<=32)
                if result['source']=='validated_archive':
                    accepted=next(a for a in result['archive_attempts'] if a.get('accepted'))
                    archive_sources.append({'schedule':schedule['id'],'task':task['task'],'source_task':accepted['proposal']['source_task'],
                        'word_length':len(accepted['proposal']['word']),'source_epoch':accepted['proposal']['source_epoch']})
        for before,after in zip(rows['stateless_hybrid'],rows['validated_memory']):
            q=after['queries']-before['queries'];a=after['execution_actions']-before['execution_actions']
            if q>0 or a>0:regressions.append({'schedule':schedule['id'],'task':after['task'],'extra_queries':q,'extra_actions':a})
    for row in totals.values():
        row['historical_queries']=207388;row['historical_input_symbols']=2784527
        row['history_plus_fresh_queries']=207388+row['queries'];row['history_plus_fresh_symbols']=2784527+row['input_symbols']
    memory=totals['validated_memory'];baseline=totals['stateless_hybrid']
    result={'goal_achieved':False,'policies':dict(totals),'regressions_vs_stateless':regressions,'failed_tasks':failures,
        'legacy_profile_errors':legacy_errors,'validated_archive_provenance':archive_sources,
        'query_reduction_percent':100*(baseline['queries']-memory['queries'])/baseline['queries'],
        'history_plus_fresh_query_reduction_percent':100*(baseline['history_plus_fresh_queries']-memory['history_plus_fresh_queries'])/baseline['history_plus_fresh_queries'],
        'extra_execution_actions_vs_stateless':memory['execution_actions']-baseline['execution_actions'],
        'physical_primary_totals':{k:sum(row[k] for row in totals.values()) for k in ('queries','input_symbols','execution_actions','task_resets')},
        'offline_correction':{k:v for k,v in load(root/'results/r21/replay/R20_CORRECTIONS.json').items() if k!='cases'},
        'scope':'Finite belief consistency and archive reuse are separate contributions; no isolated causal credit of profile projection for query savings.'}
    write(root/'verification/R21_COMPARISON.json',result)
    print(json.dumps({k:result[k] for k in ('policies','regressions_vs_stateless','failed_tasks','query_reduction_percent','history_plus_fresh_query_reduction_percent','physical_primary_totals')},indent=2))


if __name__=='__main__':main()
