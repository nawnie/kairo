import json
from pathlib import Path
from kairo_r12.benchmark import sha
from .environment import expand


def main():
    root=Path.cwd();out=root/'datasets/r15'
    if out.exists():raise FileExistsError('R15 already frozen')
    out.mkdir(parents=True)
    goals=[
        {'label':'deliver_parcel','require':['parcel_collected','delivered'],'forbid':[]},
        {'label':'inspect_workshop','require':['room:workshop'],'forbid':[]},
        {'label':'collect_parcel','require':['parcel_collected'],'forbid':[]},
        {'label':'key_then_delivery','require':['key_collected','parcel_collected','delivered'],'forbid':[]},
        {'label':'deliver_and_return','require':['parcel_collected','delivered','room:entry'],'forbid':[]},
        {'label':'deliver_without_key','require':['parcel_collected','delivered'],'forbid':['key_collected']}]
    tasks=[]
    for phase in range(3):
        for goal in goals:tasks.append({'id':f'task_{len(tasks)+1:02d}','phase':phase,'goal':goal})
    def write(name,value):(out/name).write_text(json.dumps(value,sort_keys=True,indent=2)+'\n')
    write('private_worlds.json',[{'phase':phase,'model':expand(phase)} for phase in range(3)])
    write('TASKS.json',tasks)
    protocol=json.loads((root/'datasets/r13/PROTOCOL.json').read_text())
    write('PROTOCOL.json',{'learning':protocol,'action_budget':40,'repair_limit':1,'screening_query_budget':10000,
        'random_action_seed':15151,'policies':['open_loop','repair','cold','random']})
    write('FREEZE.json',{'files':{p.name:sha(p) for p in sorted(out.glob('*.json'))},
        'protocol_markdown_sha256':sha(root/'R15_PROTOCOL.md'),'environment_sha256':sha(root/'kairo_r15/environment.py'),
        'frozen_before_planner_implementation':True,'authored_synthetic_environment':True})
    print(json.dumps({'phases':3,'tasks':len(tasks),'states':[len(expand(p)['transitions']) for p in range(3)]},indent=2))


if __name__=='__main__':main()
