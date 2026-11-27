import json
from pathlib import Path
import shutil
from kairo_r11.benchmark import write
from kairo_r12.benchmark import sha
from .environment import expand


def main():
    root=Path.cwd();out=root/'datasets/r17';out.mkdir(parents=True,exist_ok=False)
    old=json.loads((root/'datasets/r15/private_worlds.json').read_text())
    worlds=[{'phase':p,'model':expand(p)} for p in range(5)]
    assert worlds[:3]==old
    write(out/'private_worlds.json',worlds)
    shutil.copyfile(root/'results/r15/initial/LEARNING.json',out/'INITIAL_LEARNING.json')
    goals=[t['goal'] for t in json.loads((root/'datasets/r15/TASKS.json').read_text())[:6]]
    cases=[]
    for name,order in [('early',[5,0,1,2,3,4]),('late',[1,2,3,4,0,5])]:
        tasks=[]
        for block,phase in enumerate([0,1,2,0,1,3,0,1,4,0]):
            for g in order:tasks.append({'id':f'task_{len(tasks)+1:02d}','phase':phase,'block':block,'goal':goals[g]})
        cases.append({'id':name,'tasks':tasks,'random_seed':17101})
    write(out/'CASES.json',cases)
    protocol=json.loads((root/'datasets/r16/PROTOCOL.json').read_text())
    protocol.update(policies=['history','discriminate','guarded','cold'],recognition_limit=1,
        discrimination_queries=16,discrimination_symbols=512,guard_queries=256,guard_symbols=4096,recognition_word_limit=64)
    write(out/'PROTOCOL.json',protocol)
    write(out/'FREEZE.json',{'files':{p.name:sha(p) for p in sorted(out.glob('*.json'))},
        'protocol_markdown_sha256':sha(root/'R17_PROTOCOL.md'),'environment_sha256':sha(root/'kairo_r17/environment.py'),
        'source_initial_sha256':sha(root/'results/r15/initial/LEARNING.json'),
        'source_goals_sha256':sha(root/'datasets/r15/TASKS.json'),
        'source_prior_environment_sha256':sha(root/'kairo_r15/environment.py'),
        'frozen_before_selection_implementation_and_evaluation':True})
    print(json.dumps({'presentations':2,'tasks_per_presentation':60,'policies':4,'world_states':[len(w['model']['transitions']) for w in worlds]}))


if __name__=='__main__':main()
