"""Fresh-process restore and exhaustive check of saved learned models."""
import argparse
import json
from pathlib import Path
from .model import Model
from .reference import equivalence


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();root=Path.cwd()
    cases=json.loads((root/'datasets/r11/private_models.json').read_text());rows=[]
    for branch in ('r11','r11_escalation'):
        for case in cases:
            saved=json.loads((root/'results'/branch/case['id']/'LEARNING.json').read_text())
            restored=Model.from_dict(saved['model'])
            actual=equivalence(case['model'],restored.to_dict())
            expected=json.loads((root/'results'/branch/case['id']/'EVALUATION.json').read_text())['exact_equivalence']
            assert json.loads(json.dumps(actual))==expected
            rows.append({'branch':branch,'case':case['id'],'exact_equivalent':actual['equivalent'],
                         'transitions_checked':actual['transitions_checked']})
    args.output.write_text(json.dumps({'passed':True,'restored_models':len(rows),'rows':rows},indent=2)+'\n')


if __name__=='__main__': main()
