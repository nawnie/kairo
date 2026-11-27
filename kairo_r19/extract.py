"""Deterministic contents for a programmer-supplied repetition grammar."""
import json
from pathlib import Path
from kairo_r12.benchmark import sha
from kairo_r11.benchmark import write


def extract(donors):
    candidates = []; lineage = []
    for donor in donors:
        assert donor['status'] == 'success'
        first, last = donor['plans'][0], donor['plans'][-1]
        runs = []; i = 0
        while i < len(first):
            j = i + 1
            while j < len(first) and first[j] == first[i]: j += 1
            if j-i >= 2: runs.append((i,j))
            i = j
        assert runs, 'no repeated run in source'
        a,b = min(runs, key=lambda pair: (-(pair[1]-pair[0]),pair[0]))
        insertions = [i for i in range(a+1,b) if last[:i]+last[i+1:] == first]
        assert len(last) == len(first)+1 and len(insertions) == 1, 'ambiguous interruption'
        index = insertions[0]
        successful = donor['actions'][-len(last):]
        failed = donor['actions'][:-len(last)]
        assert [row['action'] for row in successful] == last
        assert failed and any(row['output'] != row['predicted'] for row in failed)
        assert [row['action'] for row in failed] == first[:len(failed)]
        repeats = [row['output'] for row in successful[a:b+1] if row['action']==first[a]]
        assert len(repeats) == b-a and len(set(repeats)) == 1
        suffix = first[b:]; assert suffix
        candidates.append({'prefix':first[:a], 'repeat':first[a], 'suffix':suffix,
            'interruption':last[index], 'repeat_output':repeats[0],
            'suffix_outputs':[row['output'] for row in successful[-len(suffix):]]})
        lineage.append({'source':donor['source'],'source_sha256':donor['source_sha256'],
            'task':donor['task'],'run_count':b-a,'interruption_offset':index-a,
            'failed_execution_actions':len(failed),'successful_execution_actions':len(successful)})
    assert candidates and all(c == candidates[0] for c in candidates)
    return {'schema':'kairo.run-interruption-macro.v1','macro':candidates[0], 'lineage':lineage,
        'representation_grammar_supplied':True,'global_world_model':False}


def main():
    root = Path.cwd(); data = root/'datasets/r19'
    artifact = extract(json.loads((data/'DONORS.json').read_text()))
    assert not (data/'MACRO.json').exists()
    write(data/'MACRO.json',artifact)
    write(data/'EXTRACTION_RECEIPT.json', {'donors_sha256':sha(data/'DONORS.json'),
        'extractor_sha256':sha(root/'kairo_r19/extract.py'),'macro_sha256':sha(data/'MACRO.json'),
        'before_new_target_evaluation':True})
    print(json.dumps(artifact))


if __name__ == '__main__': main()
