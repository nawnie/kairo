import hashlib
import json
from pathlib import Path
import shutil


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    root=Path.cwd();out=root/'datasets/r13'
    if out.exists():raise FileExistsError('R13 inputs already exist; preserve freeze')
    out.mkdir(parents=True)
    for name in ('private_models.json','PROTOCOL.json'):
        shutil.copyfile(root/'datasets/r12'/name,out/name)
    shutil.copyfile(root/'results/r12/LIBRARY.json',out/'LIBRARY.json')
    receipt={'files':{p.name:sha(p) for p in sorted(out.glob('*.json'))},
        'protocol_markdown_sha256':sha(root/'R13_PROTOCOL.md'),
        'parent_r12_freeze_sha256':sha(root/'datasets/r12/FREEZE.json'),
        'library_source_sha256':sha(root/'results/r12/LIBRARY.json'),
        'frozen_before_screening_implementation':True,'screening_query_budget':10000,
        'target_models_previously_inspected':True,'new_target_artifacts_added_to_library':False}
    (out/'FREEZE.json').write_text(json.dumps(receipt,sort_keys=True,indent=2)+'\n')
    print(json.dumps(receipt,indent=2))


if __name__=='__main__':main()
