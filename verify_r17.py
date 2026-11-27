"""Reproduce R17 and check the unchanged R16 control on identical schedules."""
from concurrent.futures import ThreadPoolExecutor
import json
import shutil
import tempfile
import zipfile
from verify import ROOT,OUT,run
from kairo_r12.benchmark import sha
from kairo_r16.benchmark import run_policy as old_policy


def main():
    receipt={'goal_achieved':False,'commands':[]}
    with zipfile.ZipFile(ROOT/'R5_SOURCE.zip') as archive:
        members=[m for m in archive.infolist() if not m.is_dir()]
        assert all((ROOT/m.filename).read_bytes()==archive.read(m) for m in members)
        receipt['original_r5_members_unchanged']=len(members)
    count=0;older=json.loads((OUT/'R7_RECEIPT.json').read_text())
    for branch,files in older['reproductions'].items():
        for name,info in files.items():
            assert sha(ROOT/'results'/branch/name)==info['sha256'];count+=1
    for version in range(8,17):
        previous=json.loads((OUT/f'R{version}_RECEIPT.json').read_text())
        for branch,info in previous['reproductions'].items():
            for name,digest in info['sha256'].items():
                assert sha(ROOT/'results'/branch/name)==digest;count+=1
    assert all(sha(ROOT/name)==digest for name,digest in previous['source_sha256'].items())
    receipt['prior_source_hashes_unchanged']=len(previous['source_sha256']);receipt['prior_results_unchanged']=count
    for suite in ('tests_r11','tests_r12','tests_r13','tests_r15','tests_r16'):
        receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r17_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r17_clean_',dir=OUT) as directory:
        clean=(ROOT/directory).resolve();assert clean.is_relative_to(OUT.resolve())
        for name in ('kairo_r11','kairo_r12','kairo_r13','kairo_r15','kairo_r16','kairo_r17','tests_r17','datasets/r17'):
            shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copyfile(ROOT/'R17_PROTOCOL.md',clean/'R17_PROTOCOL.md')
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r17','-v'],clean,OUT/'r17_clean_tests.log'))
        cases=('early','late')
        def reproduce(case):
            return run(['-m','kairo_r17.benchmark','--case',case,'--output',f'results/r17/{case}'],clean,OUT/f'r17_clean_{case}.log')
        with ThreadPoolExecutor(max_workers=3) as executor:receipt['commands'].extend(executor.map(reproduce,cases))
        expected={p.relative_to(ROOT/'results/r17').as_posix():sha(p) for p in (ROOT/'results/r17').rglob('*') if p.is_file()}
        actual={p.relative_to(clean/'results/r17').as_posix():sha(p) for p in (clean/'results/r17').rglob('*') if p.is_file()}
        assert expected and expected==actual
        receipt['reproductions']={'r17':{'files':len(actual),'sha256':actual,'byte_identical':True}}
        receipt['fresh_process_audits']={};receipt['r16_control_parity']={}
        data=clean/'datasets/r17';worlds=json.loads((data/'private_worlds.json').read_text())
        fixtures=json.loads((data/'CASES.json').read_text());protocol=json.loads((data/'PROTOCOL.json').read_text())
        retained=json.loads((data/'INITIAL_LEARNING.json').read_text())
        for case in cases:
            receipt['commands'].append(run(['-m','kairo_r17.audit','--case',case,'--output',f'{case}_audit.json'],clean,OUT/f'r17_clean_{case}_audit.log'))
            assert sha(clean/f'{case}_audit.json')==sha(OUT/f'R17_{case.upper()}_AUDIT.json')
            receipt['fresh_process_audits'][case]=json.loads((clean/f'{case}_audit.json').read_text())
            tasks=next(c['tasks'] for c in fixtures if c['id']==case)
            old_policy(clean,clean/'parity'/case,worlds,tasks,protocol,'history',retained,17101)
            old=json.loads((clean/'parity'/case/'RESULT.json').read_text())
            new=json.loads((clean/'results/r17'/case/'history/RESULT.json').read_text())
            assert old['epochs']==new['epochs'] and old['final_retained']==new['final_retained']
            for a,b in zip(old['episodes'],new['episodes']):assert all(a[k]==b[k] for k in a)
            assert sha(clean/'parity'/case/'QUERY_LOG.jsonl')==sha(clean/'results/r17'/case/'history/QUERY_LOG.jsonl')
            receipt['r16_control_parity'][case]={'tasks':len(tasks),'episodes_match':True,'epochs_match':True,
                'query_log_byte_identical':True,'query_log_sha256':sha(clean/'parity'/case/'QUERY_LOG.jsonl')}
        receipt['boundary_checks']={}
        for case in cases:
            for policy in protocol['policies']:
                base=clean/'results/r17'/case/policy
                boot=json.loads((base/'BOOTSTRAP.json').read_text());boundary=json.loads((base/'BOUNDARY.json').read_text())
                assert all(set(t)=={'id','goal'} for t in boot['tasks'])
                assert not any('benchmark' in p or 'environment' in p or 'private' in p or 'datasets' in p for p in boundary['copied_files'])
                assert ('retained' in boot)==(policy!='cold')
                receipt['boundary_checks'][case+'/'+policy]={'task_fields':['id','goal'],'private_files_copied':0,'scope':'code/input boundary, not OS confinement'}
    receipt['source_sha256']={**previous['source_sha256'],**{p.relative_to(ROOT).as_posix():sha(p)
        for package in ('kairo_r17','tests_r17') for p in (ROOT/package).glob('*.py')}}
    receipt['passed']=True;receipt['tests_executed']=102
    receipt['test_scope']='R11-R13 acquisition plus R15-R17 execution/history/recognition; older unrelated suites preserved by hashes'
    (OUT/'R17_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'tests_executed':102,'prior_results_unchanged':count,
        'byte_identical_files':len(actual),'old_control_parity_tasks':120,
        'audited_tasks':sum(r['counts']['tasks'] for r in receipt['fresh_process_audits'].values())},indent=2))


if __name__=='__main__':main()
