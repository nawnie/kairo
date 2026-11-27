"""Reproduce challenges and replay learned temporal state in a fresh process."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

from verify import ROOT,OUT,BASE,run


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    receipt={'goal_achieved':False,'commands':[]}
    extension=json.loads((OUT/'R10_PERSISTENCE_EXTENSION.json').read_text())
    assert sha(ROOT/'results/r10/SUMMARY.json')==extension['primary_summary_sha256_before_extension']
    receipt['primary_metrics_unchanged_by_persistence_extension']=True
    with zipfile.ZipFile(ROOT/'R5_SOURCE.zip') as archive:
        original=[m for m in archive.infolist() if not m.is_dir()]
        assert all((ROOT/m.filename).read_bytes()==archive.read(m) for m in original)
        receipt['original_r5_members_unchanged']=len(original)
    prior_count=0
    older=json.loads((OUT/'R7_RECEIPT.json').read_text())
    for branch,files in older['reproductions'].items():
        for name,info in files.items():
            assert sha(ROOT/'results'/branch/name)==info['sha256'];prior_count+=1
    for version in (8,9):
        previous=json.loads((OUT/f'R{version}_RECEIPT.json').read_text())
        for branch,info in previous['reproductions'].items():
            for name,digest in info['sha256'].items():
                assert sha(ROOT/'results'/branch/name)==digest;prior_count+=1
    assert all(sha(ROOT/name)==digest for name,digest in previous['source_sha256'].items())
    receipt['prior_source_hashes_unchanged']=len(previous['source_sha256'])
    receipt['prior_results_unchanged']=prior_count
    for suite in ('tests_r6a','tests_r6b','tests_r7','tests_r8','tests_r9'):
        receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r10_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r10_clean_',dir=OUT) as temporary:
        clean=Path(temporary).resolve()
        assert clean.is_relative_to(OUT.resolve())
        for name in ('kairo_r6a','kairo_r6b','kairo_r7','kairo_r8','kairo_r9','kairo_r10','tests_r10',BASE.name):
            shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        for version in ('r9','r10'): shutil.copytree(ROOT/'datasets'/version,clean/'datasets'/version)
        (clean/'results/r7').mkdir(parents=True)
        shutil.copyfile(ROOT/'results/r7/LEARNED_LIBRARY.json',clean/'results/r7/LEARNED_LIBRARY.json')
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r10','-v'],clean,OUT/'r10_clean_tests.log'))
        receipt['commands'].append(run(['-m','kairo_r10.benchmark','--data','datasets/r10','--r9-data','datasets/r9',
                                       '--library','results/r7/LEARNED_LIBRARY.json','--output','results/r10'],clean,OUT/'r10_clean_benchmark.log'))
        expected={p.name:sha(p) for p in (ROOT/'results/r10').glob('*.json')}
        actual={p.name:sha(p) for p in (clean/'results/r10').glob('*.json')}
        assert expected and expected==actual
        receipt['reproductions']={'r10':{'files':len(actual),'sha256':actual,'byte_identical':True}}
        receipt['commands'].append(run(['-m','kairo_r10.resume','--results','results/r10','--output','fresh_resume.json'],clean,OUT/'r10_fresh_resume.log'))
        resume=json.loads((clean/'fresh_resume.json').read_text())
        assert resume['passed']
        receipt['fresh_process_resume']=resume
        assert sha(clean/'results/r7/LEARNED_LIBRARY.json')==sha(ROOT/'results/r7/LEARNED_LIBRARY.json')
        receipt['r7_library_unchanged']=True
    receipt['source_sha256']={p.relative_to(ROOT).as_posix():sha(p) for package in
                             ('kairo_r6a','kairo_r6b','kairo_r7','kairo_r8','kairo_r9','kairo_r10','tests_r10')
                             for p in (ROOT/package).glob('*.py')}
    receipt['passed']=True
    (OUT/'R10_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'goal_achieved':False,'tests':70,'byte_identical_results':len(actual),
                      'prior_results_unchanged':prior_count,'fresh_process_checkpoints':resume['fresh_process_checkpoints'],
                      'fresh_process_predictions':sum(r['predictions'] for r in resume['rows'])},indent=2))


if __name__=='__main__': main()
