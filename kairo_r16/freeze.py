import json
from pathlib import Path
import shutil
from kairo_r12.benchmark import sha
from kairo_r11.benchmark import write


def main():
    root=Path.cwd();out=root/'datasets/r16';out.mkdir(parents=True,exist_ok=False)
    for source,name in [('datasets/r15/private_worlds.json','private_worlds.json'),
                        ('results/r15/initial/LEARNING.json','INITIAL_LEARNING.json')]:
        shutil.copyfile(root/source,out/name)
    goals=[t['goal'] for t in json.loads((root/'datasets/r15/TASKS.json').read_text())[:6]]
    cases=[]
    for name,phases,order,seed in [
        ('early',[0,1,1,0,2,2,0,0],[5,0,1,2,3,4],16101),
        ('late',[0,1,1,0,2,2,0,0],[1,2,3,4,0,5],16102),
        ('alternate',[0,2,2,0,1,1,0,0],[5,4,3,2,1,0],16103)]:
        tasks=[]
        for block,phase in enumerate(phases):
            for g in order:tasks.append({'id':f'task_{len(tasks)+1:02d}','phase':phase,'block':block,'goal':goals[g]})
        cases.append({'id':name,'random_seed':seed,'tasks':tasks})
    write(out/'CASES.json',cases)
    protocol=json.loads((root/'datasets/r15/PROTOCOL.json').read_text())
    protocol.update(policies=['repair','history','random_shapes','cold'],history_limit=8,
                    challenge_queries=4,challenge_symbols=160)
    write(out/'PROTOCOL.json',protocol)
    write(out/'FREEZE.json',{'files':{p.name:sha(p) for p in sorted(out.glob('*.json'))},
        'protocol_markdown_sha256':sha(root/'R16_PROTOCOL.md'),
        'source_initial_sha256':sha(root/'results/r15/initial/LEARNING.json'),
        'source_goals_sha256':sha(root/'datasets/r15/TASKS.json'),
        'source_environment_sha256':sha(root/'kairo_r15/environment.py'),
        'frozen_before_policy_implementation_and_evaluation':True})
    print(json.dumps({'presentations':len(cases),'tasks_per_presentation':48,'policies':4}))


if __name__=='__main__':main()
