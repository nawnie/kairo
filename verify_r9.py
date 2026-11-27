"""Clean reproduction, prior-source preservation and conditional-support evidence."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

from verify import ROOT,OUT,BASE,run


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    receipt={'goal_achieved':False,'commands':[]}
    with zipfile.ZipFile(ROOT/'R5_SOURCE.zip') as archive:
        members=[m for m in archive.infolist() if not m.is_dir()]
        assert all((ROOT/m.filename).read_bytes()==archive.read(m) for m in members)
        receipt['original_r5_members_unchanged']=len(members)
    older=json.loads((OUT/'R7_RECEIPT.json').read_text())
    preserved=0
    for branch,files in older['reproductions'].items():
        for name,info in files.items():
            assert sha(ROOT/'results'/branch/name)==info['sha256']
            preserved+=1
    prior=json.loads((OUT/'R8_RECEIPT.json').read_text())
    for branch,info in prior['reproductions'].items():
        for name,digest in info['sha256'].items():
            assert sha(ROOT/'results'/branch/name)==digest
            preserved+=1
    assert all(sha(ROOT/path)==digest for path,digest in prior['source_sha256'].items())
    receipt['prior_canonical_results_unchanged']=preserved
    receipt['prior_r8_receipt_source_hashes_unchanged']=len(prior['source_sha256'])
    for suite in ('tests_r6a','tests_r6b','tests_r7','tests_r8'):
        receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r9_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r9_clean_',dir=OUT) as temp:
        clean=Path(temp).resolve()
        assert clean.is_relative_to(OUT.resolve())
        for name in ('kairo_r6a','kairo_r6b','kairo_r7','kairo_r8','kairo_r9','tests_r9',BASE.name):
            shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        for branch in ('r8','r9'):
            shutil.copytree(ROOT/'datasets'/branch,clean/'datasets'/branch)
        (clean/'results/r7').mkdir(parents=True)
        shutil.copyfile(ROOT/'results/r7/LEARNED_LIBRARY.json',clean/'results/r7/LEARNED_LIBRARY.json')
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r9','-v'],clean,OUT/'r9_clean_tests.log'))
        receipt['commands'].append(run(['-m','kairo_r9.benchmark','--data','datasets/r9','--library','results/r7/LEARNED_LIBRARY.json',
                                        '--r8-data','datasets/r8','--output','results/r9'],clean,OUT/'r9_clean_benchmark.log'))
        expected={p.name:sha(p) for p in (ROOT/'results/r9').glob('*.json')}
        actual={p.name:sha(p) for p in (clean/'results/r9').glob('*.json')}
        assert expected and expected==actual
        receipt['reproductions']={'r9':{'files':len(actual),'sha256':actual,'byte_identical':True}}
        assert sha(clean/'results/r7/LEARNED_LIBRARY.json')==sha(ROOT/'results/r7/LEARNED_LIBRARY.json')
        receipt['learned_library_unchanged']=True
    receipt['source_sha256']={p.relative_to(ROOT).as_posix():sha(p) for branch in
                             ('kairo_r6a','kairo_r6b','kairo_r7','kairo_r8','kairo_r9','tests_r9')
                             for p in (ROOT/branch).glob('*.py')}
    receipt['passed']=True
    (OUT/'R9_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'goal_achieved':False,'tests':59,'byte_identical_result_files':len(actual),
                      'prior_results_unchanged':preserved,'known_outside_union_false_support_retained':4},indent=2))


if __name__=='__main__':
    main()
