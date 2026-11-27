"""Compare costs and wrong provisional switches, not only task success."""
from collections import defaultdict,Counter
import json
from pathlib import Path
from kairo_r11.benchmark import write


def main():
    root=Path.cwd();rows=defaultdict(lambda:defaultdict(int));statuses=defaultdict(Counter)
    for case in ('early','late'):
        for p in json.loads((root/f'results/r17/{case}/SUMMARY.json').read_text())['policies']:
            for key,value in p.items():
                if type(value) is int:rows[p['policy']][key]+=value
            result=json.loads((root/f'results/r17/{case}/{p["policy"]}/RESULT.json').read_text())
            for episode in result['episodes']:
                for recognition in episode['recognitions']:statuses[p['policy']][recognition['status']]+=1
    guarded=rows['guarded'];comparisons={}
    for name in ('history','discriminate','cold'):
        baseline=rows[name]
        comparisons[name]={'query_difference':guarded['end_to_end_queries']-baseline['end_to_end_queries'],
            'query_fraction_saved':1-guarded['end_to_end_queries']/baseline['end_to_end_queries'],
            'symbol_difference':guarded['end_to_end_input_symbols']-baseline['end_to_end_input_symbols'],
            'symbol_fraction_saved':1-guarded['end_to_end_input_symbols']/baseline['end_to_end_input_symbols'],
            'success_difference':guarded['successes']-baseline['successes']}
    value={'goal_achieved':False,'related_presentations':2,'policies':dict(rows),
        'recognition_statuses':{k:dict(v) for k,v in statuses.items()},'guarded_comparisons':comparisons,
        'actual_primary_work':{k:sum(p[k] for p in rows.values()) for k in ('queries','input_symbols','challenge_queries',
            'challenge_input_symbols','discrimination_queries','discrimination_symbols','guard_queries','guard_symbols',
            'execution_actions','task_resets','execution_restarts')},
        'interpretation':'Guarded reuse halves full acquisitions versus R16 history and preserves task success. Discrimination alone accepts two wrong models despite equal task success.',
        'limits':['Two schedules share one authored deterministic resettable environment.',
            'Four guarded acceptances stop at the query cap; even complete learned-state cover does not prove absence of hidden states.',
            'No novelty invention, independent replication, physical device or true-intelligence evidence.']}
    write(root/'verification/R17_COMPARISON.json',value);print(json.dumps(value,indent=2))


if __name__=='__main__':main()
