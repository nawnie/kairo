import json
from pathlib import Path
import shutil
from kairo_r11.benchmark import write
from kairo_r12.benchmark import sha
from kairo_r18.environment import expand as consecutive
from .environment import expand


def main():
    root=Path.cwd();out=root/'datasets/r20';out.mkdir(exist_ok=False)
    cases=[]
    def add(name,model,count,group):
        goal={'label':f'inspect_{count}_then_no_key_delivery','require':['room:workshop']*count+['parcel_collected','delivered'],'forbid':['key_collected']}
        cases.append({'id':name,'model':model,'goal':goal,'group':group})
    for w in json.loads((root/'datasets/r19/private_worlds.json').read_text()):add('r19_'+w['id'],w['model'],12,'r19_reused')
    for threshold,count in ((4,6),(4,20),(7,11),(7,20),(10,16),(10,20),(14,16),(14,20)):
        add(f'consecutive_{threshold}_goal_{count}',consecutive(threshold),count,'new_goal')
    for n in (3,5,9,11,15):add(f'window_{n}_goal_{n}',expand(n,True),n,'new_window_goal')
    for n,count in ((4,3),(4,6),(10,11)):add(f'cumulative_{n}_goal_{count}',expand(n,False),count,'new_cumulative_goal')
    write(out/'private_cases.json',cases)
    sources={}
    for name in ('INITIAL_LEARNING.json','MACRO.json','HISTORICAL_COSTS.json'):
        source=root/'datasets/r19'/name;sources[f'datasets/r19/{name}']=sha(source);shutil.copyfile(source,out/name)
    protocol=json.loads((root/'datasets/r19/PROTOCOL.json').read_text())
    protocol['policies']=['model_preflight','model_edit','hybrid'];protocol['local']={'query_budget':114,'symbol_budget':6000,'word_limit':40}
    write(out/'PROTOCOL.json',protocol)
    write(out/'FREEZE.json',{'files':{p.name:sha(p) for p in sorted(out.glob('*.json'))},'sources':sources,
        'protocol_sha256':sha(root/'R20_PROTOCOL.md'),'environment_sha256':sha(root/'kairo_r20/environment.py'),
        'before_policy_implementation_and_evaluation':True})
    print(json.dumps({'cases':len(cases),'groups':{g:sum(c['group']==g for c in cases) for g in sorted({c['group'] for c in cases})}}))


if __name__=='__main__':main()
