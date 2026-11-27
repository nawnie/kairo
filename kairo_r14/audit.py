"""Recompute scheduling decisions with integer cross products and physical logs."""
import argparse
import json
from pathlib import Path
from kairo_r11.model import Model
from kairo_r11.reference import execute,equivalence
from kairo_r13.robustness import rename

NAMES=('donor','systematic','random')


def decision(policy,stats,available,number,cursor,config):
    options=[s for s in NAMES if s in available]
    assert options and len(options)==len(available)
    if policy=='fixed':
        for offset in (0,1,2):
            index=(cursor+offset)%3
            if NAMES[index] in options:return NAMES[index],'cyclic',(index+1)%3
    untried=[s for s in options if stats[s]['batches']==0]
    if untried:return untried[0],'initial',cursor
    if (number+1)%config['exploration_period']==0:
        return min(options,key=lambda s:stats[s]['batches']),'explore_least_batches',cursor
    best=options[0]
    def cost(s):return stats[s]['symbols']+(stats[s].get('rebuild_symbols',0) if policy=='adaptive_delayed' else 0)+config['symbol_prior']
    for option in options[1:]:
        if (stats[option]['hits']+1)*cost(best)>(stats[best]['hits']+1)*cost(option):best=option
    return best,'observed_yield_per_symbol',cursor


def inspect(path,target):
    result=json.loads(path.read_text());allocation=result['allocation'];policy=allocation['policy'];config=allocation['config']
    records=[json.loads(line) for line in (path.parent/'QUERY_LOG.jsonl').read_text().splitlines()]
    assert len(records)==result['queries']
    assert sum(len(r['word']) for r in records)==result['input_symbols']
    needed={tuple(e['word']) for e in result['events'] if e['type']=='allocation_counterexample'}
    lengths=sorted({len(w) for w in needed});first_seen={};observations={}
    for index,record in enumerate(records,1):
        word=tuple(record['word']);output=tuple(record['output'])
        assert execute(target,word)==output
        for size in lengths:
            if size>len(word):break
            prefix=word[:size]
            if prefix in needed:
                first_seen.setdefault(prefix,index)
                assert prefix not in observations or observations[prefix]==output[:size]
                observations[prefix]=output[:size]
    history={s:{'queries':0,'symbols':0,'hits':0,'batches':0,'comparisons':0} for s in NAMES}
    if policy=='adaptive_delayed':
        for v in history.values():v.update(rebuild_queries=0,rebuild_symbols=0)
    number=cursor=last_index=0;pending=None;last_hit=None;attributed=0
    for event in result['events']:
        kind=event['type']
        if kind=='allocation_counterexample':
            word=tuple(event['word']);assert observations[word]==tuple(event['observed'])
            assert event['predicted']!=event['observed'];pending=event
        elif kind=='rebuild_attribution':
            assert policy=='adaptive_delayed' and event['source']==last_hit
            left,right=event['query_index_before'],event['query_index_after']
            assert last_index<=left<=right<=len(records);last_index=right
            assert right-left==event['queries']
            assert sum(len(r['word']) for r in records[left:right])==event['input_symbols']
            history[event['source']]['rebuild_queries']+=event['queries']
            history[event['source']]['rebuild_symbols']+=event['input_symbols']
            attributed+=1;last_hit=None
        elif kind=='allocation_batch':
            assert event['batch']==number and event['stats_before']==history
            source,reason,cursor=decision(policy,history,event['available'],number,cursor,config)
            assert source==event['source'] and reason==event['reason']
            if policy=='adaptive_delayed':
                expected={s:{**v,'symbols':v['symbols']+v['rebuild_symbols']} for s,v in history.items()}
                assert event['score_stats']==expected
            left,right=event['query_index_before'],event['query_index_after']
            assert last_index<=left<=right<=len(records);last_index=right
            assert right-left==event['queries']<=config['batch_queries']
            assert event['examined']<=config['batch_candidates']
            assert sum(len(r['word']) for r in records[left:right])==event['input_symbols']
            value=history[source];value['queries']+=event['queries'];value['symbols']+=event['input_symbols']
            value['batches']+=1;value['comparisons']+=event['comparisons']
            if event['counterexample'] is not None:
                assert pending is not None and pending['source']==source and pending['word']==event['counterexample']
                assert first_seen[tuple(pending['word'])]<=right
                value['hits']+=1;last_hit=source;pending=None
            else:assert pending is None
            number+=1
    assert history==allocation['source_stats']
    assert history['donor']['queries']<=config['donor_query_budget']
    assert sum(v['queries'] for v in history.values())+allocation['table_queries']==result['queries']
    assert sum(v['symbols'] for v in history.values())+allocation['table_symbols']==result['input_symbols']
    if policy=='adaptive_delayed':assert sum(v['rebuild_queries'] for v in history.values())<=allocation['table_queries']
    saved=result['model'];model=Model.from_dict(saved);assert model.to_dict()==saved
    exact=equivalence(target,saved)
    expected=json.loads((path.parent/'EVALUATION.json').read_text())['exact_equivalence']
    assert json.loads(json.dumps(exact))==expected
    return {'policy':policy,'batches_audited':number,'rebuild_intervals_audited':attributed,
        'exact_equivalent':exact['equivalent'],'queries_recomputed':len(records)}


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    root=Path.cwd();cases=json.loads((root/'datasets/r14/private_models.json').read_text())
    library=json.loads((root/'datasets/r14/LIBRARY.json').read_text());rows=[]
    for branch in ('r14','r14_delayed'):
        for ordering in (0,13101,13102,13103):
            worlds=rename(cases,library,ordering)[0] if ordering else cases
            targets={r['id']:r['model'] for r in worlds}
            for path in sorted((root/'results'/branch/f'order_{ordering}').rglob('LEARNING.json')):
                case=path.relative_to(root/'results'/branch/f'order_{ordering}').parts[0]
                rows.append({'path':path.relative_to(root).as_posix(),**inspect(path,targets[case])})
    args.output.write_text(json.dumps({'passed':True,'restored_models':len(rows),
        'batches_audited':sum(r['batches_audited'] for r in rows),
        'rebuild_intervals_audited':sum(r['rebuild_intervals_audited'] for r in rows),
        'scope':'integer decision replay, chronological observation and physical cost audit','rows':rows},indent=2)+'\n')


if __name__=='__main__':main()
