import csv
from decimal import Decimal
import io
import json
from pathlib import Path
import random
import shutil
from kairo_r11.benchmark import write
from kairo_r12.benchmark import sha


def main():
    root=Path.cwd();out=root/'datasets/r23';out.mkdir(exist_ok=False);sources={}
    def copy(source,name):
        shutil.copyfile(root/source,out/name);sources[source]=sha(root/source)
    copy('results/r22/files/cold_model/A/RETAINED.json','INITIAL_LEARNING.json')
    copy('results/r22/files/cold_model/A/SUMMARY.json','HISTORICAL_COSTS.json')
    copy('datasets/r22/orders_A.csv','orders_A.csv');copy('datasets/r22/expected_A.csv','expected_A.csv')
    copy('datasets/r22/FILE_PROTOCOL.json','R22_PROTOCOL.json')
    original=json.loads((root/'datasets/r22/private_file_cases.json').read_text());cases=[original[0]]
    sources['datasets/r22/private_file_cases.json']=sha(root/'datasets/r22/private_file_cases.json')
    operations=[original[0]['bindings'][f'op_{n}'] for n in range(6)]
    for i,label in enumerate(('D','E','F')):
        rows=[];totals={}
        for j in range(21+i*3):
            region=('North','South','East','West')[(j+i)%4];quantity=(j*3+i)%8
            cents=125+(j+3*i)*10327;status=' CANCELLED ' if (j+2*i)%5==0 else ' completed '
            rows.append([f'{label}-{j+1:03d}',region,status,str(quantity),f'${Decimal(cents)/100:,.2f}'])
            if status.strip().casefold()=='completed':totals[region]=totals.get(region,0)+quantity*cents
        buffer=io.StringIO(newline='');writer=csv.writer(buffer,lineterminator='\n')
        writer.writerow(['order_id','region','status','quantity','unit_price']);writer.writerows(rows)
        source=f'orders_{label}.csv';(out/source).write_bytes(buffer.getvalue().encode())
        buffer=io.StringIO(newline='');writer=csv.writer(buffer,lineterminator='\n');writer.writerow(['region','revenue'])
        writer.writerows([[r,f'{Decimal(c)/100:.2f}'] for r,c in sorted(totals.items())])
        expected=f'expected_{label}.csv';(out/expected).write_bytes(buffer.getvalue().encode())
        binding=list(operations)
        if i:random.Random(23022+i).shuffle(binding)
        cases.append({'id':label,'source':source,'expected':expected,'expected_cents':totals,
            'bindings':dict(zip([f'op_{n}' for n in range(6)],binding)),'rows':len(rows)})
    write(out/'private_cases.json',cases)
    protocol=json.loads((out/'R22_PROTOCOL.json').read_text())
    protocol.update(policies=['retain','random_challenges','plan_challenges'],challenge_queries=16,
        challenge_seed=23123,acquisitions=2,total_queries=12020,total_symbols=240240)
    write(out/'PROTOCOL.json',protocol)
    write(out/'FREEZE.json',{'files':{p.name:sha(p) for p in sorted(out.iterdir()) if p.is_file()},
        'sources':sources,'protocol_sha256':sha(root/'R23_PROTOCOL.md'),
        'before_r23_policy_evaluation':True,'known_failure':'A is the R22 retrospective failure; no private witness supplied to child.'})
    print(json.dumps({'cases':[c['id'] for c in cases],'rows':[c['rows'] for c in cases],'policies':protocol['policies']}))


if __name__=='__main__':main()
