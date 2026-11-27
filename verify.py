"""Reproduce baseline, cross-check new work, and record a clean-copy receipt."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'Kairo_Discovery_Lab_R5_Endogenous_Explanations'
OUT = ROOT / 'verification'


def run(args, cwd, log):
    completed = subprocess.run([sys.executable, *args], cwd=cwd, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, timeout=120)
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(completed.stdout, encoding='utf-8')
    if completed.returncode:
        raise RuntimeError(f'Command failed; inspect {log}')
    return {'command': [sys.executable, *args], 'cwd': str(cwd),
            'returncode': completed.returncode, 'log': str(log.relative_to(ROOT))}


def main():
    OUT.mkdir(exist_ok=True)
    receipt = {'python': sys.version, 'commands': []}
    with zipfile.ZipFile(ROOT / 'R5_SOURCE.zip') as archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        changed = [m.filename for m in members
                   if (ROOT / m.filename).read_bytes() != archive.read(m)]
    receipt['baseline_source_preservation'] = {'files_compared': len(members), 'changed': changed}
    assert not changed, changed
    commands = (
        (['-m', 'unittest', 'discover', '-s', 'tests', '-v'], BASE, 'r5_tests.log'),
        (['-m', 'kairo_r5', '--root', 'datasets', '--output', '../verification/r5'], BASE, 'r5_run.log'),
        (['-m', 'kairo_r5.independent_check', '--root', 'datasets', '--results', '../verification/r5',
          '--output', '../verification/r5/INDEPENDENT_CHECK.json'], BASE, 'r5_reference.log'),
        (['-m', 'kairo_r5.adversarial', '--output', '../verification/r5/REPRESENTATION_LIMIT.json'],
         BASE, 'r5_limit.log'),
        (['-m', 'unittest', 'discover', '-s', 'tests_r6a', '-v'], ROOT, 'r6a_tests.log'),
        (['-m', 'kairo_r6a.benchmark', '--output', 'results/r6a'], ROOT, 'r6a_run.log'),
    )
    for args, cwd, log in commands:
        receipt['commands'].append(run(args, cwd, OUT / log))
    baseline = {}
    for name in ('SUMMARY.json', 'INDEPENDENT_CHECK.json', 'REPRESENTATION_LIMIT.json'):
        old = BASE / 'results' / name
        new = OUT / 'r5' / name
        baseline[name] = {'json_equal': json.loads(old.read_text()) == json.loads(new.read_text()),
                          'bytes_equal': old.read_bytes() == new.read_bytes()}
    receipt['r5_reproduction'] = baseline
    assert all(v['json_equal'] for v in baseline.values())
    with tempfile.TemporaryDirectory(prefix='r6a_clean_', dir=OUT) as temp:
        clean = Path(temp)
        for name in ('kairo_r6a', 'tests_r6a', BASE.name):
            shutil.copytree(ROOT / name, clean / name, ignore=shutil.ignore_patterns('__pycache__'))
        run(['-m', 'unittest', 'discover', '-s', 'tests_r6a', '-v'], clean, OUT / 'r6a_clean_tests.log')
        run(['-m', 'kairo_r6a.benchmark', '--output', 'results'], clean, OUT / 'r6a_clean_run.log')
        hashes = {}
        for path in sorted((ROOT / 'results/r6a').rglob('*.json')):
            rel = path.relative_to(ROOT / 'results/r6a')
            first = hashlib.sha256(path.read_bytes()).hexdigest()
            second = hashlib.sha256((clean / 'results' / rel).read_bytes()).hexdigest()
            hashes[rel.as_posix()] = {'sha256': first, 'clean_copy_sha256': second, 'equal': first == second}
        receipt['r6a_clean_reproduction'] = hashes
        assert all(v['equal'] for v in hashes.values())
    receipt['passed'] = True
    (OUT / 'RECEIPT.json').write_bytes((json.dumps(receipt, indent=2) + '\n').encode())
    print(json.dumps({'passed': True, 'r5_source_files_unchanged': len(members),
                      'r5_json_results_identical': len(baseline),
                      'r6a_json_files_byte_identical': len(hashes)}, indent=2))


if __name__ == '__main__':
    main()
