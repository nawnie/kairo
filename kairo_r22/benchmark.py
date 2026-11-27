"""R21 schedules with only negative-aware archive ordering changed."""
import argparse
import io
import json
from pathlib import Path
from kairo_r11.benchmark import write
from kairo_r11.reference import execute
from kairo_r19.client import satisfies
from kairo_r20.benchmark import Host
from kairo_r21.benchmark import profile_errors
from .file_benchmark import frozen
from .process import child


def run(root,out,schedule_id):
    data,load=frozen(root);schedule=next(s for s in load('private_schedules.json') if s['id']==schedule_id)
    protocol=load('PROTOCOL.json');initial=load('INITIAL_LEARNING.json');macro=load('MACRO.json');summary=[]
    for policy in ('validated_memory','unchecked_memory'):
        memory=None;rows=[]
        for task in schedule['tasks']:
            dest=out/policy/task['id'];target=schedule['worlds'][task['phase']];goal=task['goal']
            boot={'task':task['id'],'alphabet':target['alphabet'],'goal':goal,'protocol':protocol,'retained':initial,
                'macro':{k:macro[k] for k in ('schema','macro','representation_grammar_supplied','global_world_model')},
                'policy':policy,'memory':memory}
            host=Host(target,protocol,'hybrid',io.StringIO())
            result=child(root,dest,boot,host,'kairo_r22.memory_client')
            assert host.aq==0 and result['queries']==host.queries and result['input_symbols']==host.symbols
            write(dest/'MEMORY.json',result['memory'])
            attempts=[]
            for attempt in result['archive_attempts']:
                proposal=attempt['proposal'];observed=list(execute(target,proposal['word']))
                attempts.append({'goal_met_in_current_world':satisfies(goal,observed),
                    'labels_match_current_world':observed==proposal['outputs']})
            errors=profile_errors(result['memory'],target,macro['macro'])
            write(dest/'EVALUATION.json',{'archive_proposal_evaluations':attempts,'final_profile_current_world_errors':errors})
            row={'task':task['id'],'policy':policy,'status':result['status'],'source':result['source'],
                'queries':host.queries,'input_symbols':host.symbols,'execution_actions':host.steps,
                'archive_attempts':len(attempts),'archive_validation_failures':sum(r['validated'] and not r.get('accepted',False) for r in result['archive_attempts']),
                'final_profile_errors':len(errors),'new_epoch_conflicts':result['new_epoch_conflicts']}
            write(dest/'SUMMARY.json',row);rows.append(row);memory=json.loads((dest/'MEMORY.json').read_text())
        total={'policy':policy,'tasks':rows,'successes':sum(r['status']=='success' for r in rows),
            **{key:sum(r[key] for r in rows) for key in ('queries','input_symbols','execution_actions')}}
        write(out/policy/'SUMMARY.json',total);summary.append(total)
    write(out/'SUMMARY.json',{'schedule':schedule_id,'policies':summary,'goal_achieved':False})
    print(json.dumps({'schedule':schedule_id,'policies':[{k:v for k,v in p.items() if k!='tasks'} for p in summary]}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--schedule',required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();run(Path.cwd(),args.output,args.schedule)
