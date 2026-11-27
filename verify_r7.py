"""Verify isolated training, frozen transfer, constraint equivalence and shared regressions."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

from verify import ROOT, OUT, BASE, run


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    receipt = {'goal_achieved': False, 'commands': [], 'reproductions': {}}
    with zipfile.ZipFile(ROOT / 'R5_SOURCE.zip') as archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        assert all((ROOT / m.filename).read_bytes() == archive.read(m) for m in members)
    receipt['r5_original_members_unchanged'] = len(members)
    for suite in ('tests_r6a', 'tests_r6b', 'tests_r7'):
        receipt['commands'].append(run(['-m', 'unittest', 'discover', '-s', suite, '-v'], ROOT, OUT / f'r7_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r7_clean_', dir=OUT) as temporary:
        clean = Path(temporary).resolve()
        assert clean.is_relative_to(OUT.resolve())
        training = clean / 'training_only'
        training.mkdir()
        # This subprocess has no R7 private truth, transfer inputs, evaluator or
        # fixture generator in its working copy. It is not an OS security sandbox.
        learner_files = ('__init__.py', 'boolean.py', 'constraints.py', 'programs.py', 'learn.py')
        for name in learner_files:
            target = training / 'kairo_r7' / name
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / 'kairo_r7' / name, target)
        for relative in ('kairo_r6a/__init__.py', 'kairo_r6a/programs.py',
                         BASE.name + '/kairo_r5/__init__.py', BASE.name + '/kairo_r5/models.py'):
            target = training / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)
        shutil.copyfile(ROOT / 'datasets/r7/training_public.json', training / 'training_public.json')
        receipt['training_copy_input_files'] = [p.relative_to(training).as_posix() for p in training.rglob('*.json')]
        assert receipt['training_copy_input_files'] == ['training_public.json']
        run(['-m', 'kairo_r7.learn', '--training-public', 'training_public.json', '--output', 'learned.json'],
            training, OUT / 'r7_isolated_training.log')
        receipt['isolated_library_sha256'] = digest(training / 'learned.json')
        assert digest(training / 'learned.json') == digest(ROOT / 'results/r7/LEARNED_LIBRARY.json')
        # Only after the learned library is frozen do we materialize test inputs.
        evaluation = clean / 'evaluation'
        evaluation.mkdir()
        for name in ('kairo_r6a', 'kairo_r6b', 'kairo_r7', BASE.name):
            shutil.copytree(ROOT / name, evaluation / name, ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(ROOT / 'datasets/r7', evaluation / 'datasets/r7')
        (evaluation / 'results/r7').mkdir(parents=True)
        shutil.copyfile(training / 'learned.json', evaluation / 'results/r7/LEARNED_LIBRARY.json')
        for name, arguments, expected in (
            ('r6a', ['-m', 'kairo_r6a.benchmark', '--output', 'results/r6a'], ROOT / 'results/r6a'),
            ('r6b', ['-m', 'kairo_r6b.benchmark', '--output', 'results/r6b'], ROOT / 'results/r6b'),
            ('r7', ['-m', 'kairo_r7.benchmark', '--data', 'datasets/r7', '--library', 'results/r7/LEARNED_LIBRARY.json',
                    '--output', 'results/r7'], ROOT / 'results/r7'),
        ):
            run(arguments, evaluation, OUT / f'r7_clean_{name}.log')
            comparisons = {}
            for path in sorted((evaluation / 'results' / name).rglob('*.json')):
                relative = path.relative_to(evaluation / 'results' / name)
                comparisons[relative.as_posix()] = {'sha256': digest(expected / relative),
                                                    'clean_sha256': digest(path),
                                                    'equal': digest(expected / relative) == digest(path)}
            assert all(c['equal'] for c in comparisons.values()), name
            receipt['reproductions'][name] = comparisons
    receipt['passed'] = True
    (OUT / 'R7_RECEIPT.json').write_bytes((json.dumps(receipt, indent=2) + '\n').encode())
    print(json.dumps({'passed': True, 'true_intelligence_achieved': False,
                      'training_inputs': receipt['training_copy_input_files'],
                      'byte_identical_json_counts': {k: len(v) for k, v in receipt['reproductions'].items()}}, indent=2))


if __name__ == '__main__':
    main()
