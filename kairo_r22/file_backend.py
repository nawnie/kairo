"""Private real-file tools. No authored transition table and no learner imports."""
from collections import deque
import csv
from decimal import Decimal,InvalidOperation
import io
import json
from pathlib import Path


class FileTools:
    names=('rows.json','totals.json','report.csv')
    def __init__(self,root,source,expected,bindings):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.source=Path(source).resolve();self.expected=Path(expected).read_bytes();self.bindings=dict(bindings)
        self.meters={'reads':0,'writes':0,'unlinks':0,'resets':0,'actions':0}

    def path(self,name):
        assert name in self.names
        path=(self.root/name).resolve();assert path.is_relative_to(self.root)
        return path

    def read(self,name):
        path=self.path(name)
        if not path.exists():return None
        self.meters['reads']+=1;return path.read_bytes()

    def write(self,name,data):
        self.path(name).write_bytes(data);self.meters['writes']+=1

    def unlink(self,name):
        path=self.path(name)
        if path.exists():path.unlink();self.meters['unlinks']+=1

    def reset(self):
        for name in self.names:self.unlink(name)
        self.meters['resets']+=1

    def json_read(self,name):
        value=self.read(name);return json.loads(value) if value is not None else None

    def set_json(self,name,value,invalidate):
        encoded=json.dumps(value,sort_keys=True,separators=(',',':')).encode()
        if self.read(name)!=encoded:
            for other in invalidate:self.unlink(other)
            self.write(name,encoded)

    def step(self,action):
        operation=self.bindings[action];self.meters['actions']+=1
        if operation=='ingest':
            self.meters['reads']+=1
            with self.source.open(newline='',encoding='utf-8') as stream:rows=list(csv.DictReader(stream))
            self.set_json('rows.json',rows,('totals.json','report.csv'));return 'rows_loaded'
        if operation in ('filter','numbers','aggregate'):
            rows=self.json_read('rows.json')
            if rows is None:return 'no_rows'
            if operation=='filter':
                rows=[r for r in rows if r['status'].strip().casefold()=='completed']
                self.set_json('rows.json',rows,('totals.json','report.csv'));return 'rows_filtered'
            if operation=='numbers':
                try:
                    for row in rows:
                        quantity=int(row['quantity'].strip());amount=Decimal(row['unit_price'].strip().replace('$','').replace(',',''))*100
                        if quantity<0 or amount<0 or amount!=amount.to_integral_value():return 'invalid_number'
                        row['_q']=quantity;row['_c']=int(amount)
                except (ValueError,InvalidOperation):return 'invalid_number'
                self.set_json('rows.json',rows,('totals.json','report.csv'));return 'numbers_ready'
            if any('_q' not in r or '_c' not in r for r in rows):return 'numbers_required'
            totals={}
            for row in rows:
                region=row['region'].strip();totals[region]=totals.get(region,0)+row['_q']*row['_c']
            self.set_json('totals.json',totals,('report.csv',));return 'totals_ready'
        if operation=='save':
            totals=self.json_read('totals.json')
            if totals is None:return 'no_totals'
            buffer=io.StringIO(newline='');writer=csv.writer(buffer,lineterminator='\n');writer.writerow(['region','revenue'])
            writer.writerows([[region,f'{value//100}.{value%100:02d}'] for region,value in sorted(totals.items())])
            self.write('report.csv',buffer.getvalue().encode());return 'report_saved'
        assert operation=='verify'
        value=self.read('report.csv')
        return 'no_report' if value is None else 'report_verified' if value==self.expected else 'report_mismatch'

    def snapshot(self):
        return {name:self.path(name).read_bytes().hex() for name in self.names if self.path(name).exists()}

    def restore(self,snapshot):
        assert set(snapshot)<=set(self.names);self.reset()
        for name,value in snapshot.items():self.write(name,bytes.fromhex(value))


def explore(backend,cap=64):
    backend.reset();initial=backend.snapshot();key=lambda s:json.dumps(s,sort_keys=True)
    ids={key(initial):'s0'};queue=deque([initial]);transitions={};alphabet=sorted(backend.bindings)
    while queue:
        snapshot=queue.popleft();edges={}
        for action in alphabet:
            backend.restore(snapshot);output=backend.step(action);target=backend.snapshot();signature=key(target)
            if signature not in ids:
                if len(ids)>=cap:return {'complete':False,'states':len(ids),'cap':cap,'model':None}
                ids[signature]=f's{len(ids)}';queue.append(target)
            edges[action]=[ids[signature],output]
        transitions[ids[key(snapshot)]]=edges
    return {'complete':True,'states':len(ids),'cap':cap,
        'model':{'initial':'s0','alphabet':alphabet,'transitions':transitions},
        'scope':'Reachable bytes of three owned work files for this fixed CSV/tool adapter; evaluator-only.'}
