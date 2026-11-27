import json
from pathlib import Path
import shutil
from kairo_r12.benchmark import sha


def main():
    root=Path.cwd();out=root/'datasets/r14'
    if out.exists():raise FileExistsError('R14 input freeze already exists')
    out.mkdir(parents=True)
    for name in ('private_models.json','PROTOCOL.json','LIBRARY.json'):
        shutil.copyfile(root/'datasets/r13'/name,out/name)
    receipt={'files':{p.name:sha(p) for p in sorted(out.glob('*.json'))},
        'protocol_markdown_sha256':sha(root/'R14_PROTOCOL.md'),
        'library_source_sha256':sha(root/'results/r12/LIBRARY.json'),
        'frozen_before_allocation_implementation':True,'orderings':[0,13101,13102,13103],
        'policies':['fixed','adaptive'],'batch_queries':64,'batch_candidates':512,
        'donor_query_budget':10000,'exploration_period':4,'symbol_prior':1024}
    (out/'FREEZE.json').write_text(json.dumps(receipt,sort_keys=True,indent=2)+'\n')
    print(json.dumps(receipt,indent=2))


if __name__=='__main__':main()
