"""Retrospective comparison with the stronger measured R13 reference."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent


def main():
    reference={}
    for ordering in (0,13101,13102,13103):
        branch='r13' if ordering==0 else f'r13_robustness/seed_{ordering}'
        for row in json.loads((ROOT/'results'/branch/'SUMMARY.json').read_text())['cases']:
            if row['policy']=='screened_learned':reference[(ordering,row['case'])]=row
    records=[]
    for branch,policy in (('r14','fixed'),('r14','adaptive'),('r14_delayed','adaptive_delayed')):
        pairs=[]
        for ordering in (0,13101,13102,13103):
            for row in json.loads((ROOT/'results'/branch/f'order_{ordering}'/'SUMMARY.json').read_text())['cases']:
                if row['policy']!=policy:continue
                old=reference[(ordering,row['case'])]
                pairs.append({'ordering':ordering,'case':row['case'],
                    'query_delta':row['queries']-old['queries'],'symbol_delta':row['input_symbols']-old['input_symbols'],
                    'reference_exact':old['exact_equivalent'],'candidate_exact':row['exact_equivalent']})
        assert len(pairs)==len(reference)==20
        lost=sum(r['reference_exact'] and not r['candidate_exact'] for r in pairs)
        gained=sum(not r['reference_exact'] and r['candidate_exact'] for r in pairs)
        q=sum(r['query_delta'] for r in pairs);symbols=sum(r['symbol_delta'] for r in pairs)
        decision='not_promoted' if lost or (gained==0 and q>=0 and symbols>=0) else 'requires_further_evaluation'
        records.append({'policy':policy,'matched_presentations':len(pairs),'query_delta':q,'symbol_delta':symbols,
            'exact_outcomes_lost':lost,'exact_outcomes_gained':gained,'decision':decision,'pairs':pairs})
    result={'goal_achieved':False,'reference':'R13 screened_learned','scope':'retrospective checkpoint review, not learner feedback or a preregistered acceptance test',
        'reference_queries':sum(r['queries'] for r in reference.values()),
        'reference_input_symbols':sum(r['input_symbols'] for r in reference.values()),'candidates':records}
    (ROOT/'verification/R14_COMPARISON.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps([{k:v for k,v in row.items() if k!='pairs'} for row in records],indent=2))


if __name__=='__main__':main()
