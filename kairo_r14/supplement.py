import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from kairo_r11.benchmark import evaluate,write
from kairo_r11.reference import execute
from kairo_r12.benchmark import sha
from kairo_r12.transfer import select_seeds
from kairo_r13.robustness import rename


def learn_in_process(target,protocol,seeds,output,policy,config):
    records=[];queries=symbols=0;result=None;root=Path(__file__).resolve().parents[1]
    files={'kairo_r11':('__init__.py','model.py','learn.py'),
           'kairo_r12':('__init__.py','transfer.py','compact.py'),
           'kairo_r13':('__init__.py','screen.py'),
           'kairo_r14':('__init__.py','allocate.py','delayed.py','delayed_client.py')}
    with tempfile.TemporaryDirectory(prefix='r12_learner_') as temp:
        working=Path(temp)
        for package,names in files.items():
            (working/package).mkdir()
            for name in names:shutil.copyfile(root/package/name,working/package/name)
        copied=sorted(p.relative_to(working).as_posix() for p in working.rglob('*') if p.is_file())
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'};env.pop('PYTHONPATH',None)
        with (output/'CHILD_STDERR.log').open('w') as errors:
            process=subprocess.Popen([sys.executable,'-m','kairo_r14.delayed_client'],cwd=working,env=env,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,text=True,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                process.stdin.write(json.dumps({'alphabet':target['alphabet'],'protocol':protocol,'seeds':seeds,'policy':policy,'config':config})+'\n');process.stdin.flush()
                for line in process.stdout:
                    request=json.loads(line)
                    if request.get('op')=='result':result=request['result'];break
                    if request.get('op')!='query':raise ValueError('unsupported operation')
                    word=request['word']
                    if not isinstance(word,list) or any(type(a) is not str or a not in target['alphabet'] for a in word):raise ValueError('invalid query')
                    if queries>=protocol['query_budget'] or symbols+len(word)>protocol['symbol_budget']:
                        response={'error':'budget_exhausted'}
                    else:
                        response={'output':execute(target,word)};queries+=1;symbols+=len(word)
                        records.append({'word':word,'output':response['output']})
                    process.stdin.write(json.dumps(response)+'\n');process.stdin.flush()
                process.stdin.close();exitcode=process.wait()
            finally:
                if process.poll() is None:process.terminate();process.wait()
                process.stdout.close()
                if not process.stdin.closed:process.stdin.close()
        if result is None or exitcode!=0:raise RuntimeError('learner failed; inspect stderr')
    assert queries==result['queries'] and symbols==result['input_symbols']
    with (output/'QUERY_LOG.jsonl').open('w') as file:
        for row in records:file.write(json.dumps(row,sort_keys=True,separators=(',',':'))+'\n')
    return result,records,{'learner_working_copy':copied,'bootstrap_fields':['alphabet','protocol','seeds','policy','config'],
        'environment_files_in_learner_copy':[],'teacher_equivalence_calls':0,'prior_response_labels_reused':0,
        'child_exitcode':exitcode,'queries':queries,'input_symbols':symbols,
        'scope':'process/code/input boundary, not OS filesystem confinement'}


def run(root,output,ordering):
    data=root/'datasets/r14';frozen=json.loads((data/'FREEZE.json').read_text())
    assert ordering in frozen['orderings']
    assert all(sha(data/name)==digest for name,digest in frozen['files'].items())
    assert sha(root/'R14_PROTOCOL.md')==frozen['protocol_markdown_sha256']
    assert sha(root/'results/r12/LIBRARY.json')==frozen['library_source_sha256']
    cases=json.loads((data/'private_models.json').read_text());library=json.loads((data/'LIBRARY.json').read_text())
    if ordering:
        cases,library,mapping,checked=rename(cases,library,ordering)
        write(output/'RENAME.json',{'mapping':mapping,'sampled_reference_traces_preserved':checked})
    protocol=json.loads((data/'PROTOCOL.json').read_text())
    config={key:frozen[key] for key in ('batch_queries','batch_candidates','donor_query_budget','exploration_period','symbol_prior')}
    primary=root/'results/r14'
    primary_hashes={p.relative_to(primary).as_posix():sha(p) for p in primary.rglob('*') if p.is_file()}
    rows=[]
    for case in cases[1:]:
        seeds=select_seeds(library,case['model']['alphabet'],'learned_table',protocol['control_seed'])
        for policy in ('adaptive_delayed',):
            out=output/case['id']/policy;out.mkdir(parents=True,exist_ok=True)
            result,records,boundary=learn_in_process(case['model'],protocol,seeds,out,policy,config)
            evaluation=evaluate(case['model'],result['model'],records,protocol)
            write(out/'SEEDS.json',seeds);write(out/'LEARNING.json',result)
            write(out/'BOUNDARY.json',boundary);write(out/'EVALUATION.json',evaluation)
            row={'case':case['id'],'policy':policy,'queries':result['queries'],'input_symbols':result['input_symbols'],
                'states':len(result['model']['transitions']) if result['model'] else 0,
                'learner_stop':result['status'],'exact_equivalent':evaluation['exact_equivalence']['equivalent'],
                'heldout_correct':evaluation['heldout_correct'],'heldout_words':evaluation['heldout_words'],
                'allocation':result['allocation']}
            rows.append(row);print(json.dumps({'ordering':ordering,**row}),flush=True)
    assert sha(root/'results/r12/LIBRARY.json')==frozen['library_source_sha256']
    assert primary_hashes=={p.relative_to(primary).as_posix():sha(p) for p in primary.rglob('*') if p.is_file()}
    write(output/'SUMMARY.json',{'goal_achieved':False,'ordering':ordering,'cases':rows,
        'library_unchanged':True,'scope':'post-result delayed rebuild-cost attribution on existing tasks'})


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--ordering',type=int,required=True)
    args=p.parse_args();run(Path.cwd(),args.output,args.ordering)
