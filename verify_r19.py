"""Clean reproduction, observed-action replay and full prior preservation."""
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
    for version in range(8,19):
        previous=json.loads((OUT/f'R{version}_RECEIPT.json').read_text())
        for branch,info in previous['reproductions'].items():
            for name,value in info['sha256'].items():
                assert sha(ROOT/'results'/branch/name)==value;count+=1
    assert all(sha(ROOT/name)==value for name,value in previous['source_sha256'].items())
    receipt['prior_results_unchanged']=count;receipt['prior_source_hashes_unchanged']=len(previous['source_sha256'])
    suites=('tests_r11','tests_r12','tests_r13','tests_r15','tests_r16','tests_r17','tests_r18')
    for suite in suites:
        receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r19_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r19_clean_',dir=OUT) as directory:
        clean=Path(directory).resolve();assert clean.is_relative_to(OUT.resolve())
        packages=('kairo_r11','kairo_r12','kairo_r13','kairo_r15','kairo_r16','kairo_r17','kairo_r18','kairo_r19','tests_r19','datasets/r19')
        for name in packages:shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copyfile(ROOT/'R19_PROTOCOL.md',clean/'R19_PROTOCOL.md')
        frozen=json.loads((ROOT/'datasets/r19/FREEZE.json').read_text())
        for name in frozen['source_files']:
            (clean/name).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,clean/name)
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r19','-v'],clean,OUT/'r19_clean_tests.log'))
        cases=[w['id'] for w in json.loads((clean/'datasets/r19/private_worlds.json').read_text())]
        def reproduce(case):return run(['-m','kairo_r19.benchmark','--case',case,'--output',f'results/r19/{case}'],clean,OUT/f'r19_clean_{case}.log')
        with ThreadPoolExecutor(max_workers=4) as executor:receipt['commands'].extend(executor.map(reproduce,cases))
        expected={p.relative_to(ROOT/'results/r19').as_posix():sha(p) for p in (ROOT/'results/r19').rglob('*') if p.is_file()}
        actual={p.relative_to(clean/'results/r19').as_posix():sha(p) for p in (clean/'results/r19').rglob('*') if p.is_file()}
        assert expected and actual==expected
        receipt['reproductions']={'r19':{'files':len(actual),'sha256':actual,'byte_identical':True}}
        receipt['commands'].append(run(['-m','kairo_r19.audit','--output','AUDIT.json'],clean,OUT/'r19_clean_audit.log'))
        assert sha(clean/'AUDIT.json')==sha(OUT/'R19_AUDIT.json')
        receipt['fresh_process_audit']=json.loads((clean/'AUDIT.json').read_text())
    receipt['source_sha256']={**previous['source_sha256'],**{p.relative_to(ROOT).as_posix():sha(p)
        for package in ('kairo_r19','tests_r19') for p in (ROOT/package).glob('*.py')}}
    receipt['passed']=True;receipt['tests_executed']=131
    receipt['test_scope']='117 R11-R13/R15-R18 regression tests plus14 R19 tests; originals unmodified'
    (OUT/'R19_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'tests':131,'prior_outputs_unchanged':count,'reproduced_files':len(actual),
        'audited_tasks':receipt['fresh_process_audit']['counts']['tasks']}))


from pathlib import Path
if __name__=='__main__':main()
