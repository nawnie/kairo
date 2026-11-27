import json
from pathlib import Path
import shutil
from kairo_r11.benchmark import write
from kairo_r12.benchmark import sha
from kairo_r20.environment import expand


def main():
    root=Path.cwd();out=root/'datasets/r21';out.mkdir(exist_ok=False);sources={}
    for name in ('INITIAL_LEARNING.json','MACRO.json','HISTORICAL_COSTS.json','PROTOCOL.json'):
        source=root/'datasets/r20'/name;shutil.copyfile(source,out/name);sources[f'datasets/r20/{name}']=sha(source)
    protocol=json.loads((out/'PROTOCOL.json').read_text());protocol['policies']=['stateless_hybrid','validated_memory','unchecked_memory']
    protocol['archive_attempts']=2;write(out/'PROTOCOL.json',protocol)
    schedules=[]
    def goal(n,delivery=True):
        return {'label':f'observe_{n}_then_'+('deliver' if delivery else 'collect'),
            'require':['room:workshop']*n+['parcel_collected']+(['delivered'] if delivery else []),'forbid':['key_collected']}
    for n in (5,9,13):
        schedule=[(0,goal(n)),(0,goal(n)),(0,goal(n-1)),(1,goal(n)),(1,goal(n-1)),
                  (0,goal(n)),(0,goal(n,False)),(0,goal(0)),(0,goal(n+2))]
        schedules.append({'id':f'window_{n}','worlds':[expand(n,True),expand(n+1,False)],
            'tasks':[{'id':f'task_{i+1:02d}','phase':phase,'goal':g} for i,(phase,g) in enumerate(schedule)]})
    write(out/'private_schedules.json',schedules)
    replays=[]
    for path in sorted((root/'results/r20').glob('*/hybrid/RESULT.json')):
        value=json.loads(path.read_text());name=path.relative_to(root).as_posix();sources[name]=sha(path)
        replays.append({'source':name,'source_sha256':sources[name],'query_trace':value['query_trace'],
            'actions':value['actions'],'macro':value['macro']})
    write(out/'R20_TRACE_REPLAY.json',replays)
    write(out/'FREEZE.json',{'files':{p.name:sha(p) for p in sorted(out.glob('*.json'))},'sources':sources,
        'protocol_sha256':sha(root/'R21_PROTOCOL.md'),'source_environment_sha256':sha(root/'kairo_r20/environment.py'),
        'before_r21_policy_implementation_and_evaluation':True})
    print(json.dumps({'schedules':3,'tasks_per_schedule':9,'policies':3,'legacy_replays':len(replays)}))


if __name__=='__main__':main()
