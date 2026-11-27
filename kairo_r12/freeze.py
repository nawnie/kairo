import hashlib
import json
from pathlib import Path
import re
import tempfile
from kairo_r11.sources import parse_dot


def parse_extended(path):
    original=Path(path).read_text()
    normalized=re.sub(r'(?m)^(__start0\s*->\s*[A-Za-z_0-9]+)\s*;\s*$',r'\1 [label=""];',original)
    with tempfile.TemporaryDirectory(prefix='r12_dot_') as directory:
        p=Path(directory)/'data.dot';p.write_text(normalized)
        return parse_dot(p)


def main():
    root=Path.cwd();out=root/'datasets/r12';source=root/'sources/r12/aalpy'
    if (out/'FREEZE.json').exists(): raise FileExistsError('R12 is already frozen')
    source_receipt=json.loads((source/'SOURCE_RECEIPT.json').read_text())
    rows=[]
    for f in source_receipt['files']:
        assert hashlib.sha256((source/f['path']).read_bytes()).hexdigest()==f['sha256']
        if not f['path'].endswith('.dot'):continue
        rows.append({'id':f'case_{len(rows):02d}','role':'donor' if not rows else 'target',
                     'source_path':f['path'],'source_sha256':f['sha256'],'model':parse_extended(source/f['path'])})
    out.mkdir(parents=True,exist_ok=True)
    def write(name,value): (out/name).write_text(json.dumps(value,sort_keys=True,indent=2)+'\n')
    write('private_models.json',rows)
    write('PROTOCOL.json',{'query_budget':100000,'symbol_budget':2000000,'round_budget':30,
        'middle_depth':2,'random_probes':300,'random_max_length':40,'seed':12121,
        'heldout_words':2000,'heldout_max_length':64,'heldout_seed':12123,'control_seed':12122})
    donors={str(p.relative_to(root).as_posix()):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((root/'results/r11_escalation').glob('*/LEARNING.json'))}
    write('FREEZE.json',{'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.glob('*.json'))},
        'source_receipt_sha256':hashlib.sha256((source/'SOURCE_RECEIPT.json').read_bytes()).hexdigest(),
        'protocol_markdown_sha256':hashlib.sha256((root/'R12_PROTOCOL.md').read_bytes()).hexdigest(),
        'r11_donor_hashes':donors,'frozen_before_transfer_implementation':True})
    print(json.dumps([{'id':r['id'],'role':r['role'],'states':len(r['model']['transitions']),
                      'alphabet':r['model']['alphabet']} for r in rows],indent=2))


if __name__=='__main__':main()
