"""Aggregate frozen related presentations without claiming independent samples."""
from collections import defaultdict
import json
from pathlib import Path
from kairo_r11.benchmark import write


def main():
    root=Path.cwd();rows=defaultdict(lambda:defaultdict(int));cases=[]
    for name in ('early','late','alternate'):
        summary=json.loads((root/f'results/r16/{name}/SUMMARY.json').read_text());cases.append(summary)
        for policy in summary['policies']:
            for key,value in policy.items():
                if type(value) is int:rows[policy['policy']][key]+=value
    h=rows['history'];cold=rows['cold'];old=rows['repair']
    report={'goal_achieved':False,'related_presentations':3,'policies':dict(rows),
        'history_vs_repair':{'additional_successes':h['successes']-old['successes'],
            'additional_queries_including_challenges':h['end_to_end_queries']-old['end_to_end_queries'],
            'additional_execution_actions':h['execution_actions']-old['execution_actions']},
        'history_vs_cold':{'queries_saved':cold['end_to_end_queries']-h['end_to_end_queries'],
            'query_fraction_saved':1-h['end_to_end_queries']/cold['end_to_end_queries'],
            'input_symbols_saved':cold['end_to_end_input_symbols']-h['end_to_end_input_symbols'],
            'input_symbol_fraction_saved':1-h['end_to_end_input_symbols']/cold['end_to_end_input_symbols']},
        'actual_r16_primary_work':{'acquisition_queries':sum(p['queries'] for p in rows.values()),
            'challenge_queries':sum(p['challenge_queries'] for p in rows.values()),
            'acquisition_input_symbols':sum(p['input_symbols'] for p in rows.values()),
            'challenge_input_symbols':sum(p['challenge_input_symbols'] for p in rows.values()),
            'execution_actions':sum(p['execution_actions'] for p in rows.values()),
            'task_resets':sum(p['task_resets'] for p in rows.values()),
            'execution_restarts':sum(p['execution_restarts'] for p in rows.values())},
        'interpretation':'Historical plan challenges recover six missed feasible tasks on these schedules at higher cost than R15 repair. Cold achieves equal success at greater acquisition cost.',
        'limitations':['One authored resettable world with three related presentations.',
            'Random shapes use each control own history; histories and realized probe counts diverge.',
            'Archived plans cover previously learned possibilities only; no guarantee for novel paths.',
            'Full reacquisition still follows each detected change; this does not isolate seed transfer.',
            'No independent replication, physical device or intelligence proof.']}
    write(root/'verification/R16_COMPARISON.json',report);print(json.dumps(report,indent=2))


if __name__=='__main__':main()
