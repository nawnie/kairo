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


POLICIES=('cold','unconditional','screened_learned','screened_random')


def learn_in_process(target,protocol,seeds,output,policy,screening_budget):
    records=[];queries=symbols=0;result=None;root=Path(__file__).resolve().parents[1]
    files={'kairo_r11':('__init__.py','model.py','learn.py'),
           'kairo_r12':('__init__.py','transfer.py','compact.py'),
           'kairo_r13':('__init__.py','screen.py','client.py')}
    with tempfile.TemporaryDirectory(prefix='r12_learner_') as temp:
        working=Path(temp)
        for package,names in files.items():
            (working/package).mkdir()
            for name in names:shutil.copyfile(root/package/name,working/package/name)
        copied=sorted(p.relative_to(working).as_posix() for p in working.rglob('*') if p.is_file())
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'};env.pop('PYTHONPATH',None)
        with (output/'CHILD_STDERR.log').open('w') as errors:
            process=subprocess.Popen([sys.executable,'-m','kairo_r13.client'],cwd=working,env=env,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,text=True,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                process.stdin.write(json.dumps({'alphabet':target['alphabet'],'protocol':protocol,'seeds':seeds,'policy':policy,'screening_budget':screening_budget})+'\n');process.stdin.flush()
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
    return result,records,{'learner_working_copy':copied,'bootstrap_fields':['alphabet','protocol','seeds','policy','screening_budget'],
        'environment_files_in_learner_copy':[],'teacher_equivalence_calls':0,'prior_response_labels_reused':0,
        'child_exitcode':exitcode,'queries':queries,'input_symbols':symbols,
        'scope':'process/code/input boundary, not OS filesystem confinement'}


def run(root,output):
    data=root/'datasets/r13';frozen=json.loads((data/'FREEZE.json').read_text())
    assert all(sha(data/name)==digest for name,digest in frozen['files'].items())
    assert sha(root/'R13_PROTOCOL.md')==frozen['protocol_markdown_sha256']
    assert sha(root/'results/r12/LIBRARY.json')==frozen['library_source_sha256']
    cases=json.loads((data/'private_models.json').read_text())
    protocol=json.loads((data/'PROTOCOL.json').read_text());library=json.loads((data/'LIBRARY.json').read_text())
    rows=[];control_parity=[]
    for case in cases[1:]:
        for policy in POLICIES:
            underlying='cold' if policy=='cold' else 'random_table' if policy=='screened_random' else 'learned_table'
            seeds=select_seeds(library,case['model']['alphabet'],underlying,protocol['control_seed'])
            out=output/case['id']/policy;out.mkdir(parents=True,exist_ok=True)
            result,records,boundary=learn_in_process(case['model'],protocol,seeds,out,policy,frozen['screening_query_budget'])
            evaluation=evaluate(case['model'],result['model'],records,protocol)
            write(out/'SEEDS.json',seeds);write(out/'LEARNING.json',result)
            write(out/'BOUNDARY.json',boundary);write(out/'EVALUATION.json',evaluation)
            if policy in ('cold','unconditional'):
                prior=root/'results/r12_compact'/case['id']/underlying
                for name in ('LEARNING.json','EVALUATION.json','QUERY_LOG.jsonl'):
                    assert sha(out/name)==sha(prior/name),(case['id'],policy,name)
                control_parity.append({'case':case['id'],'policy':policy,'three_files_byte_identical_to_r12':True})
            row={'case':case['id'],'policy':policy,'queries':result['queries'],'input_symbols':result['input_symbols'],
                'states':len(result['model']['transitions']) if result['model'] else 0,
                'learner_stop':result['status'],'exact_equivalent':evaluation['exact_equivalence']['equivalent'],
                'heldout_correct':evaluation['heldout_correct'],'heldout_words':evaluation['heldout_words'],
                'screening':result.get('screening'),
                'observed_counterexamples':sum(e['type']=='observed_counterexample' for e in result['events'])}
            rows.append(row);print(json.dumps(row),flush=True)
    assert sha(root/'results/r12/LIBRARY.json')==frozen['library_source_sha256']
    write(output/'SUMMARY.json',{'goal_achieved':False,'cases':rows,'control_parity':control_parity,
        'library_unchanged':True,'library_sha256':frozen['library_source_sha256'],
        'scope':'iterative evaluation of evidence-gated transfer; full intelligence unproven'})


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();run(Path.cwd(),args.output)
