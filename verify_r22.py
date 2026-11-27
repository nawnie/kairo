"""Clean reproduction of R22, actual file audit and prior evidence preservation."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from verify import ROOT,OUT
from kairo_r12.benchmark import sha


def run(args,cwd,log):
    # Real disk queries and replay are slower than the earlier table-only jobs.
    completed=subprocess.run([sys.executable,*args],cwd=cwd,text=True,stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},timeout=600,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    log.write_text(completed.stdout,encoding='utf-8')
    assert completed.returncode==0, f'Failed; inspect {log}'
    return {'arguments':args,'returncode':0,'log':log.relative_to(ROOT).as_posix(),'timeout_seconds':600}


def main():
    receipt={'goal_achieved':False,'commands':[]}
    new_source={p.relative_to(ROOT).as_posix():sha(p)
        for package in ('kairo_r22','tests_r22') for p in (ROOT/package).glob('*.py')}
    with zipfile.ZipFile(ROOT/'R5_SOURCE.zip') as archive:
        members=[m for m in archive.infolist() if not m.is_dir()]
        assert all((ROOT/m.filename).read_bytes()==archive.read(m) for m in members)
        receipt['original_r5_members_unchanged']=len(members)
    count=0;older=json.loads((OUT/'R7_RECEIPT.json').read_text())
    for branch,files in older['reproductions'].items():
        for name,info in files.items():assert sha(ROOT/'results'/branch/name)==info['sha256'];count+=1
    for version in range(8,22):
        previous=json.loads((OUT/f'R{version}_RECEIPT.json').read_text())
        for branch,info in previous['reproductions'].items():
            for name,value in info['sha256'].items():assert sha(ROOT/'results'/branch/name)==value;count+=1
    assert all(sha(ROOT/name)==value for name,value in previous['source_sha256'].items())
    receipt['prior_results_unchanged']=count;receipt['prior_source_hashes_unchanged']=len(previous['source_sha256'])
    suites=('tests_r11','tests_r12','tests_r13','tests_r15','tests_r16','tests_r17','tests_r18','tests_r19','tests_r20','tests_r21')
    for suite in suites:receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r22_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r22_clean_',dir=OUT) as directory:
        clean=Path(directory).resolve();assert clean.is_relative_to(OUT.resolve())
        for name in ('kairo_r11','kairo_r12','kairo_r13','kairo_r15','kairo_r16','kairo_r17','kairo_r18','kairo_r19','kairo_r20','kairo_r21','kairo_r22','tests_r22','datasets/r22'):
            shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copyfile(ROOT/'R22_PROTOCOL.md',clean/'R22_PROTOCOL.md')
        frozen=json.loads((ROOT/'datasets/r22/FREEZE.json').read_text())
        for name in frozen['sources']:
            (clean/name).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,clean/name)
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r22','-v'],clean,OUT/'r22_clean_tests.log'))
        def reproduce(case):
            if case=='files':args=['-m','kairo_r22.file_benchmark','--output','results/r22/files']
            else:args=['-m','kairo_r22.benchmark','--schedule',case,'--output',f'results/r22/memory/{case}']
            return run(args,clean,OUT/f'r22_clean_{case}.log')
        with ThreadPoolExecutor(max_workers=4) as executor:
            receipt['commands'].extend(executor.map(reproduce,('files','window_5','window_9','window_13')))
        expected={p.relative_to(ROOT/'results/r22').as_posix():sha(p) for p in (ROOT/'results/r22').rglob('*') if p.is_file()}
        actual={p.relative_to(clean/'results/r22').as_posix():sha(p) for p in (clean/'results/r22').rglob('*') if p.is_file()}
        assert expected and expected==actual
        receipt['reproductions']={'r22':{'files':len(actual),'sha256':actual,'byte_identical':True}}
        receipt['commands'].append(run(['-m','kairo_r22.audit','--output','AUDIT.json'],clean,OUT/'r22_clean_audit.log'))
        assert sha(clean/'AUDIT.json')==sha(OUT/'R22_AUDIT.json')
        receipt['fresh_process_audit']=json.loads((clean/'AUDIT.json').read_text())
    assert all(sha(ROOT/name)==value for name,value in new_source.items()), 'Source changed during verification'
    receipt['source_sha256']={**previous['source_sha256'],**new_source}
    tests=sum(int(re.search(r'Ran (\d+) tests?',(ROOT/c['log']).read_text()).group(1))
        for c in receipt['commands'] if 'unittest' in c['arguments'])
    receipt.update(passed=True,tests_executed=tests)
    (OUT/'R22_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'tests':tests,'prior_outputs_unchanged':count,'reproduced_files':len(actual),
        'audited_tasks':receipt['fresh_process_audit']['counts']['memory_tasks']+receipt['fresh_process_audit']['counts']['file_tasks']}))


if __name__=='__main__':main()
