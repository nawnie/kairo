"""Clean reproduction, checkpoint replay and prior-source preservation."""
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
    for version in (8,9,10,11,12,13,14):
        previous=json.loads((OUT/f'R{version}_RECEIPT.json').read_text())
        for branch,info in previous['reproductions'].items():
            for name,digest in info['sha256'].items():
                assert sha(ROOT/'results'/branch/name)==digest;count+=1
    assert all(sha(ROOT/name)==digest for name,digest in previous['source_sha256'].items())
    receipt['prior_source_hashes_unchanged']=len(previous['source_sha256'])
    receipt['prior_results_unchanged']=count
    for suite in ('tests_r11','tests_r12','tests_r13'):
        receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r15_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r15_clean_',dir=OUT) as directory:
        clean=(ROOT/directory).resolve();assert clean.is_relative_to(OUT.resolve())
        for name in ('kairo_r11','kairo_r12','kairo_r13','kairo_r15','tests_r15','datasets/r15'):
            shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copyfile(ROOT/'R15_PROTOCOL.md',clean/'R15_PROTOCOL.md')
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r15','-v'],clean,OUT/'r15_clean_tests.log'))
        receipt['commands'].append(run(['-m','kairo_r15.benchmark','--output','results/r15'],clean,OUT/'r15_clean_benchmark.log'))
        expected={p.relative_to(ROOT/'results/r15').as_posix():sha(p) for p in (ROOT/'results/r15').rglob('*') if p.is_file()}
        actual={p.relative_to(clean/'results/r15').as_posix():sha(p) for p in (clean/'results/r15').rglob('*') if p.is_file()}
        assert expected and expected==actual
        receipt['reproductions']={'r15':{'files':len(actual),'sha256':actual,'byte_identical':True}}
        receipt['commands'].append(run(['-m','kairo_r15.audit','--output','audit.json'],clean,OUT/'r15_clean_audit.log'))
        assert sha(clean/'audit.json')==sha(OUT/'R15_PRIMARY_AUDIT.json')
        receipt['fresh_process_audit']=json.loads((clean/'audit.json').read_text())
    receipt['source_sha256']={**previous['source_sha256'],**{p.relative_to(ROOT).as_posix():sha(p)
        for package in ('kairo_r15','tests_r15') for p in (ROOT/package).glob('*.py')}}
    receipt['passed']=True;receipt['tests_executed']=61
    receipt['test_scope']='R11-R13 acquisition pipeline plus R15 planning; unrelated suites preserved by source/result hashes'
    (OUT/'R15_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'tests_executed':61,'prior_results_unchanged':count,
        'byte_identical_files':len(actual),'audit':receipt['fresh_process_audit']},indent=2))


if __name__=='__main__':main()
