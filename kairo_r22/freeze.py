import csv
from decimal import Decimal
import io
import json
from pathlib import Path
import shutil
from kairo_r11.benchmark import write
from kairo_r12.benchmark import sha


def main():
    root=Path.cwd();out=root/'datasets/r22';out.mkdir(exist_ok=False);sources={}
    for name in ('INITIAL_LEARNING.json','MACRO.json','HISTORICAL_COSTS.json','PROTOCOL.json','private_schedules.json'):
        source=root/'datasets/r21'/name;shutil.copyfile(source,out/name);sources[f'datasets/r21/{name}']=sha(source)
    for p in sorted((root/'results/r21').glob('window_*/**/SUMMARY.json')):
        name=p.relative_to(root).as_posix();sources[name]=sha(p)
    fixtures=[]
    for i,label in enumerate(('A','B','C')):
        records=[];totals={}
        for j in range(12+i*3):
            region=('North','South','East','West')[(j+i)%4];quantity=(j*3+i)%7+1
            cents=125+(j+2*i)*237;status=' cancelled ' if (j+i)%5==0 else ' Completed '
            price=f'${Decimal(cents)/100:,.2f}'
            records.append([f'{label}-{j+1:03d}',region,status,str(quantity),price])
            # Frozen answer uses numeric construction inputs, not backend parsing.
            if status.strip().lower()=='completed':totals[region]=totals.get(region,0)+quantity*cents
        input_buffer=io.StringIO(newline='');writer=csv.writer(input_buffer,lineterminator='\n')
        writer.writerow(['order_id','region','status','quantity','unit_price']);writer.writerows(records)
        source_name=f'orders_{label}.csv';(out/source_name).write_bytes(input_buffer.getvalue().encode())
        expected_buffer=io.StringIO(newline='');writer=csv.writer(expected_buffer,lineterminator='\n')
        writer.writerow(['region','revenue']);writer.writerows([[region,f'{Decimal(value)/100:.2f}'] for region,value in sorted(totals.items())])
        expected_name=f'expected_{label}.csv';(out/expected_name).write_bytes(expected_buffer.getvalue().encode())
        bindings=['save','numbers','verify','ingest','aggregate','filter'] if label!='C' else ['filter','verify','aggregate','save','numbers','ingest']
        fixtures.append({'id':label,'source':source_name,'expected':expected_name,'expected_cents':totals,
            'bindings':dict(zip([f'op_{n}' for n in range(6)],bindings)),'rows':len(records)})
    write(out/'private_file_cases.json',fixtures)
    original=json.loads((out/'PROTOCOL.json').read_text());learning=original['learning']
    learning.update(query_budget=6000,symbol_budget=120000,middle_depth=1,random_probes=80,random_max_length=16,round_budget=20,seed=22121)
    write(out/'FILE_PROTOCOL.json',{'learning':learning,'screening_query_budget':1000,'total_queries':6004,
        'total_symbols':120048,'decision_queries':4,'action_budget':12,'archive_attempts':2,
        'policies':['cold_model','retained_model','evidence_first'],'state_cap':64})
    write(out/'FREEZE.json',{'files':{p.name:sha(p) for p in sorted(out.iterdir()) if p.is_file()},'sources':sources,
        'protocol_sha256':sha(root/'R22_PROTOCOL.md'),'before_r22_backend_and_policy_implementation':True,
        'source_kind':'Authored fixtures; expected totals computed from numeric generator inputs independently of backend parsing.'})
    print(json.dumps({'file_datasets':3,'rows':[c['rows'] for c in fixtures],'regression_schedules':3}))


if __name__=='__main__':main()
