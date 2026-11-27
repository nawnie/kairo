import json
from pathlib import Path
import shutil
from kairo_r11.benchmark import write
from kairo_r12.benchmark import sha
from .environment import expand


def main():
    root=Path.cwd();out=root/'datasets/r18';out.mkdir(parents=True,exist_ok=False)
    prior=json.loads((root/'datasets/r15/private_worlds.json').read_text())
    worlds=prior[:2]+[{'phase':i+2,'threshold':n,'model':expand(n)} for i,n in enumerate((3,5,9))]
    write(out/'private_worlds.json',worlds)
    shutil.copyfile(root/'results/r15/initial/LEARNING.json',out/'INITIAL_LEARNING.json')
    goals=[t['goal'] for t in json.loads((root/'datasets/r15/TASKS.json').read_text())[:6]]
    cases=[]
    for i,n in enumerate((3,5,9)):
        compound={'label':f'inspect_{n}_then_delivery_without_key','require':['room:workshop']*n+['parcel_collected','delivered'],'forbid':['key_collected']}
        schedule=[(0,goals[5]),(1,goals[5]),(i+2,goals[5]),(i+2,compound),(i+2,compound),(i+2,goals[4]),(0,compound),(i+2,compound)]
        tasks=[{'id':f'task_{j+1:02d}','phase':phase,'goal':goal} for j,(phase,goal) in enumerate(schedule)]
        cases.append({'id':f'threshold_{n}','tasks':tasks,'random_seed':18101})
    write(out/'CASES.json',cases)
    protocol=json.loads((root/'datasets/r17/PROTOCOL.json').read_text());protocol['policies']=['guarded','feedback','cold']
    write(out/'PROTOCOL.json',protocol)
    write(out/'FREEZE.json',{'files':{p.name:sha(p) for p in sorted(out.glob('*.json'))},
        'protocol_markdown_sha256':sha(root/'R18_PROTOCOL.md'),'environment_sha256':sha(root/'kairo_r18/environment.py'),
        'source_initial_sha256':sha(root/'results/r15/initial/LEARNING.json'),
        'source_prior_environment_sha256':sha(root/'kairo_r15/environment.py'),
        'frozen_before_feedback_implementation_and_evaluation':True})
    print(json.dumps({'presentations':3,'tasks_per_presentation':8,'policies':3,'world_states':[len(w['model']['transitions']) for w in worlds]}))


if __name__=='__main__':main()
