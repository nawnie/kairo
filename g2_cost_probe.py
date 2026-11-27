import itertools,json,tempfile
from pathlib import Path
from kairo_r68.backend import GraphWorkflow
ROOT=Path(__file__).resolve().parent
def main():
    case={'bindings':{f'op_{i}':x for i,x in enumerate(('begin','left','right','merge','commit','inspect','reopen','close'))},'expected_path':['L']}; words=[list(w) for n in range(1,5) for w in itertools.product(sorted(case['bindings']),repeat=n)]
    rows=[]
    for cap in (8,16,32,64,128):
        with tempfile.TemporaryDirectory(prefix='kairo_g2_') as d:
            w=GraphWorkflow(Path(d)/'workflow',case); used=0; symbols=0
            for word in words:
                if used>=cap: break
                for a in word:
                    w.step(a); symbols+=1
                used+=1
            rows.append({'cap':cap,'queries':used,'input_symbols':symbols,'stopped_at_cap':used==cap})
    report={'schema':'kairo.g2.cap-probe.v1','caps':rows,'required_caps':[8,16,32,64,128],'matched_pool':False,'learner_quality_scored':False,'goal_achieved':False}; (ROOT/'verification/AUDIT_G2.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps(report,sort_keys=True))
if __name__=='__main__':main()
