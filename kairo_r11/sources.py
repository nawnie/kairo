"""Strict data-only reader for the small pinned DOT subset."""
import hashlib
import json
from pathlib import Path
import re

ID=r'(?:"[^"\\]+"|[A-Za-z_0-9]+)'
EDGE=re.compile(rf'^({ID})\s*->\s*({ID})\s*\[(.*)\]\s*;?$')
NODE=re.compile(rf'^({ID})\s*\[(.*)\]\s*;?$')
LABEL=re.compile(r'label\s*=\s*("(?:\\.|[^"\\])*"|[^,\]\s]+)')


def text(token):
    return json.loads(token) if token.startswith('"') else token


def parse_dot(path,moore=False):
    nodes={};edges=[];initial=None
    for raw in Path(path).read_text().splitlines():
        line=raw.strip()
        if not line or line.startswith('digraph ') or line=='}': continue
        match=EDGE.fullmatch(line)
        if match:
            start,end,attrs=match.groups();start,end=text(start),text(end)
            label=LABEL.search(attrs)
            if label is None: raise ValueError('edge without label')
            label=text(label[1])
            if start=='__start0':
                if initial is not None: raise ValueError('multiple start markers')
                initial=end
            else: edges.append((start,end,label))
            continue
        match=NODE.fullmatch(line)
        if match:
            name,attrs=match.groups();name=text(name)
            label=LABEL.search(attrs)
            if name!='__start0':
                if name in nodes or label is None: raise ValueError('invalid node')
                nodes[name]=text(label[1])
            continue
        raise ValueError(f'unsupported DOT statement: {line[:100]}')
    if initial not in nodes: raise ValueError('missing valid start state')
    transitions={name:{} for name in nodes}
    for source,target,label in edges:
        if source not in nodes or target not in nodes: raise ValueError('undeclared state')
        if moore: action,output=label,nodes[target]
        else:
            if '/' not in label: raise ValueError('Mealy edge lacks output')
            action,output=(part.strip() for part in label.split('/',1))
        if not action or action in transitions[source]: raise ValueError('empty input or nondeterministic edge')
        transitions[source][action]=[target,output]
    alphabet=sorted({a for edges in transitions.values() for a in edges})
    if not alphabet or any(set(edges)!=set(alphabet) for edges in transitions.values()):
        raise ValueError('model is not total deterministic over its alphabet')
    return {'initial':initial,'alphabet':alphabet,'transitions':transitions,
            'observation_semantics':'destination output after input' if moore else 'edge output'}


def freeze(root,source):
    if (root/'FREEZE.json').exists(): raise FileExistsError('Do not overwrite R11 freeze')
    receipt=json.loads((source/'SOURCE_RECEIPT.json').read_text())
    hashes={f['path']:hashlib.sha256((source/f['path']).read_bytes()).hexdigest() for f in receipt['files']}
    assert all(hashes[f['path']]==f['sha256'] for f in receipt['files'])
    rows=[]
    for f in receipt['files']:
        if not f['path'].endswith('.dot'): continue
        model=parse_dot(source/f['path'],moore=f['path'].endswith('car_alarm.dot'))
        rows.append({'id':f'case_{len(rows)+1:02d}','source_path':f['path'],
                     'model':model,'source_sha256':f['sha256']})
    root.mkdir(parents=True,exist_ok=True)
    def write(name,value): (root/name).write_text(json.dumps(value,sort_keys=True,indent=2)+'\n')
    write('private_models.json',rows)
    write('PROTOCOL.json',{'query_budget':50000,'symbol_budget':500000,'round_budget':20,
                          'middle_depth':2,'random_probes':300,'random_max_length':40,'seed':11111,
                          'heldout_words':2000,'heldout_max_length':64,'heldout_seed':11112})
    write('FREEZE.json',{'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.glob('*.json'))},
                        'source_files':hashes,'source_commit':receipt['commit'],'frozen_before_learner_implementation':True})
    print(json.dumps([{'id':r['id'],'source':r['source_path'],'states':len(r['model']['transitions']),
                       'inputs':len(r['model']['alphabet'])} for r in rows],indent=2))


if __name__=='__main__':
    workspace=Path(__file__).resolve().parents[1]
    freeze(workspace/'datasets/r11',workspace/'sources/r11/aalpy')
