"""Aggregate observed task-feedback gains and preserved hidden-state failures."""
from collections import defaultdict
import json
from pathlib import Path
from kairo_r11.benchmark import write


def main():
    root=Path.cwd();rows=defaultdict(lambda:defaultdict(int));per_case={}
    for case in ('threshold_3','threshold_5','threshold_9'):
        summary=json.loads((root/f'results/r18/{case}/SUMMARY.json').read_text());per_case[case]=summary['policies']
        for policy in summary['policies']:
            for key,value in policy.items():
                if type(value) is int:rows[policy['policy']][key]+=value
    feedback=rows['feedback'];comparisons={}
    for policy in ('guarded','cold'):
        baseline=rows[policy]
        comparisons[policy]={'additional_successes':feedback['successes']-baseline['successes'],
            'query_difference':feedback['end_to_end_queries']-baseline['end_to_end_queries'],
            'input_symbol_difference':feedback['end_to_end_input_symbols']-baseline['end_to_end_input_symbols'],
            'execution_action_difference':feedback['execution_actions']-baseline['execution_actions']}
    audits=[json.loads((root/f'verification/R18_THRESHOLD_{n}_AUDIT.json').read_text())['counts'] for n in (3,5,9)]
    value={'goal_achieved':False,'related_threshold_presentations':3,'policies':dict(rows),'feedback_comparisons':comparisons,
        'audit_totals':{key:sum(a.get(key,0) for a in audits) for key in sorted({k for a in audits for k in a})},
        'interpretation':'Prioritizing actual failure experiments solves all21 feasible task instances; original guarded and cold each solve15. Feedback still initially accepts three wrong archived models before compound failures expose hidden state.',
        'limitations':['One authored deterministic resettable world, three threshold variants; goals intentionally match thresholds.',
            'Workaround uses a permitted intervening action, not consecutive inspections; no natural-language goal learning.',
            'No evidence that feedback prevents every guard false acceptance or scales beyond these query caps.',
            'Feedback rejection safeguard is unit-tested but no primary acquisition triggered it.',
            'No independent scientific replication, live device, neural training or true-intelligence proof.']}
    write(root/'verification/R18_COMPARISON.json',value);print(json.dumps(value,indent=2))


if __name__=='__main__':main()
