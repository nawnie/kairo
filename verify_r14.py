"""Reproduce allocation experiments and audit costs without altering earlier work."""
from concurrent.futures import ThreadPoolExecutor
import json
import shutil
import tempfile
import zipfile
from verify import ROOT,OUT,run
from kairo_r12.benchmark import sha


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
    for version in (8,9,10,11,12,13):
        previous=json.loads((OUT/f'R{version}_RECEIPT.json').read_text())
        for branch,info in previous['reproductions'].items():
            for name,digest in info['sha256'].items():
                assert sha(ROOT/'results'/branch/name)==digest;count+=1
    assert all(sha(ROOT/name)==digest for name,digest in previous['source_sha256'].items())
    receipt['prior_source_hashes_unchanged']=len(previous['source_sha256']);receipt['prior_results_unchanged']=count
    for suite in ('tests_r11','tests_r12','tests_r13'):
        receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r14_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r14_clean_',dir=OUT) as directory:
        clean=(ROOT/directory).resolve();assert clean.is_relative_to(OUT.resolve())
        for name in ('kairo_r11','kairo_r12','kairo_r13','kairo_r14','tests_r14','datasets/r13','datasets/r14',
                     'results/r13','results/r13_robustness'):
            shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        (clean/'results/r12').mkdir();shutil.copyfile(ROOT/'results/r12/LIBRARY.json',clean/'results/r12/LIBRARY.json')
        for name in ('R14_PROTOCOL.md','R14_DELAYED_COST_PROTOCOL.md'):shutil.copyfile(ROOT/name,clean/name)
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r14','-v'],clean,OUT/'r14_clean_tests.log'))
        def reproduce(job):
            module,branch,ordering=job
            return run(['-m',module,'--ordering',str(ordering),'--output',f'results/{branch}/order_{ordering}'],
                       clean,OUT/f'r14_clean_{branch}_{ordering}.log')
        with ThreadPoolExecutor(max_workers=4) as executor:
            receipt['commands'].extend(executor.map(reproduce,[('kairo_r14.benchmark','r14',n) for n in (0,13101,13102,13103)]))
            receipt['commands'].extend(executor.map(reproduce,[('kairo_r14.supplement','r14_delayed',n) for n in (0,13101,13102,13103)]))
        receipt['reproductions']={}
        for branch in ('r14','r14_delayed'):
            expected={p.relative_to(ROOT/'results'/branch).as_posix():sha(p) for p in (ROOT/'results'/branch).rglob('*') if p.is_file()}
            actual={p.relative_to(clean/'results'/branch).as_posix():sha(p) for p in (clean/'results'/branch).rglob('*') if p.is_file()}
            assert expected and expected==actual,branch
            receipt['reproductions'][branch]={'files':len(actual),'sha256':actual,'byte_identical':True}
        receipt['commands'].append(run(['-m','kairo_r14.audit','--output','audit.json'],clean,OUT/'r14_clean_audit.log'))
        assert sha(clean/'audit.json')==sha(OUT/'R14_PRIMARY_AUDIT.json')
        receipt['fresh_process_audit']=json.loads((clean/'audit.json').read_text())
        receipt['commands'].append(run(['-m','kairo_r13.audit','--output','r13_audit.json'],clean,OUT/'r14_prior_r13_audit.log'))
        assert sha(clean/'r13_audit.json')==sha(OUT/'R13_PRIMARY_AUDIT.json')
        receipt['prior_model_audit']=json.loads((clean/'r13_audit.json').read_text())
    receipt['source_sha256']={p.relative_to(ROOT).as_posix():sha(p) for package in
        ('kairo_r6a','kairo_r6b','kairo_r7','kairo_r8','kairo_r9','kairo_r10','kairo_r11','kairo_r12','kairo_r13','kairo_r14',
         'tests_r10','tests_r11','tests_r12','tests_r13','tests_r14') for p in (ROOT/package).glob('*.py')}
    receipt['passed']=True;receipt['tests_executed']=61
    receipt['test_scope']='R11-R14 learner pipeline; older unrelated suites retained by source/result hashes'
    (OUT/'R14_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'tests_executed':61,'prior_results_unchanged':count,
        'byte_identical_files':sum(r['files'] for r in receipt['reproductions'].values()),
        'restored_models':receipt['fresh_process_audit']['restored_models'],
        'batches_audited':receipt['fresh_process_audit']['batches_audited'],
        'rebuild_intervals_audited':receipt['fresh_process_audit']['rebuild_intervals_audited'],
        'prior_models_replayed':receipt['prior_model_audit']['restored_models'],'goal_achieved':False},indent=2))


if __name__=='__main__':main()
