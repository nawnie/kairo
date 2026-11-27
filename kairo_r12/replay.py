"""Restore all non-null saved R12 models and reproduce exact outcomes."""
import argparse
import json
from pathlib import Path
from kairo_r11.model import Model
from kairo_r11.reference import equivalence


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    root=Path.cwd();cases=json.loads((root/'datasets/r12/private_models.json').read_text())
    targets={r['id']:r['model'] for r in cases};rows=[];absent=[]
    for branch in ('r12','r12_compact'):
        for path in sorted((root/'results'/branch).rglob('LEARNING.json')):
            relative=path.relative_to(root/'results'/branch)
            case='case_00' if relative.parts[0]=='donor' else relative.parts[0]
            saved=json.loads(path.read_text())['model']
            expected=json.loads((path.parent/'EVALUATION.json').read_text())['exact_equivalence']
            if saved is None:
                assert not expected['equivalent'];absent.append(path.relative_to(root).as_posix());continue
            restored=Model.from_dict(saved)
            assert restored.to_dict()==saved
            actual=equivalence(targets[case],restored.to_dict())
            assert json.loads(json.dumps(actual))==expected
            rows.append({'path':path.relative_to(root).as_posix(),'equivalent':actual['equivalent']})
    args.output.write_text(json.dumps({'passed':True,'restored_models':len(rows),'absent_models':absent,'rows':rows},indent=2)+'\n')


if __name__=='__main__':main()
