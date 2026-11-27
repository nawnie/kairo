import copy
import json
from pathlib import Path
import tempfile
import unittest
from kairo_r11.learn import Learner
from kairo_r11.reference import execute,equivalence
from kairo_r12.transfer import select_seeds,TransferLearner
from kairo_r12.benchmark import learn_in_process,export_donor
from kairo_r12.freeze import parse_extended

ROOT=Path(__file__).resolve().parents[1]
P={'query_budget':1000,'symbol_budget':10000,'round_budget':20,'middle_depth':2,
   'random_probes':20,'random_max_length':10,'seed':9}


def library():
    return {'donors':[{'alphabet':['a','b'],'learning_sha256':'sample',
        'access_words':[[],['a'],['b','a']],'distinguishing_suffixes':[['a'],['b'],['b','a']]}]}


class TransferTests(unittest.TestCase):
    def test_cold_ignores_library(self):
        seeds=select_seeds(library(),['a','b'],'cold',0)
        self.assertEqual((seeds['access_words'],seeds['suffixes'],seeds['donor_hashes']),([],[],[]))

    def test_incompatible_donors_rejected_without_symbol_mapping(self):
        seeds=select_seeds(library(),['x','y'],'learned_table',0)
        self.assertEqual(seeds['donor_hashes'],[])

    def test_partial_alphabet_filters_whole_words(self):
        value=library();value['donors'][0]['alphabet'].append('c')
        value['donors'][0]['access_words'] += [['a','c','b']]
        seeds=select_seeds(value,['a','b'],'learned_table',0)
        self.assertEqual(seeds['access_words'],[('a',),('b','a')])
        self.assertNotIn(('a','b'),seeds['access_words'])

    def test_suffix_policy_has_no_access_transfer(self):
        seeds=select_seeds(library(),['a','b'],'learned_suffixes',0)
        self.assertEqual(seeds['access_words'],[])
        self.assertEqual(seeds['suffixes'],[('b','a')])

    def test_random_shape_is_repeatable_and_does_not_mutate_library(self):
        value=library();before=copy.deepcopy(value)
        a=select_seeds(value,['a','b'],'random_table',42)
        b=select_seeds(value,['a','b'],'random_table',42)
        self.assertEqual(a,b);self.assertEqual(value,before)
        self.assertEqual(sorted(map(len,a['access_words'])),[1,2])
        self.assertEqual(sorted(map(len,a['suffixes'])),[2])

    def test_seeded_prefixes_are_closed_and_cache_remains_empty(self):
        seeds=select_seeds(library(),['a','b'],'learned_table',0)
        learner=TransferLearner(['a','b'],lambda w:(),P,seeds)
        self.assertTrue({(),('b',),('b','a')}<=learner.prefixes)
        self.assertEqual(learner.cache,{():()})
        self.assertEqual(learner.queries,0)

    def test_cold_matches_unmodified_r11_learning(self):
        query=lambda w:tuple(str(i%2) for i in range(len(w)))
        original=Learner(['a','b'],query,P).run()
        transfer=TransferLearner(['a','b'],query,P,select_seeds(library(),['a','b'],'cold',0)).run()
        transfer['events']=transfer['events'][1:]
        self.assertEqual(original,transfer)

    def test_transfer_reobserves_changed_outputs(self):
        target={'initial':'s','alphabet':['a','b'],'transitions':{'s':{'a':['s','new'],'b':['s','new']}}}
        calls=[]
        def query(word):calls.append(word);return execute(target,word)
        learner=TransferLearner(['a','b'],query,P,select_seeds(library(),['a','b'],'learned_table',0))
        result=learner.run()
        self.assertEqual(len(calls),result['queries'])
        self.assertTrue(equivalence(target,result['model'])['equivalent'])

    def test_budget_applies_to_transferred_experiments(self):
        learner=TransferLearner(['a','b'],lambda w:self.fail('over budget'),{**P,'query_budget':0},
            select_seeds(library(),['a','b'],'learned_table',0))
        result=learner.run()
        self.assertIsNone(result['model']);self.assertEqual(result['queries'],0)

    def test_limits_seed_volume(self):
        value=library();value['donors'][0]['access_words']=[['a']*i for i in range(1,101)]
        value['donors'][0]['distinguishing_suffixes']=[['b']*i for i in range(2,101)]
        seeds=select_seeds(value,['a','b'],'learned_table',0)
        self.assertEqual(len(seeds['access_words']),64);self.assertEqual(len(seeds['suffixes']),32)

    def test_external_source_normalization_is_data_only(self):
        source=ROOT/'sources/r12/aalpy/DotModels/TCP/tcp_server_bsd_trans.dot'
        target=parse_extended(source)
        self.assertEqual(target['initial'],'s0')
        self.assertEqual(len(target['transitions']),55)
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'bad.dot';p.write_text(source.read_text()+'\nprint("execute")\n')
            with self.assertRaises(ValueError):parse_extended(p)

    def test_child_inputs_and_costs_exclude_target_truth(self):
        target={'initial':'s','alphabet':['a','b'],'transitions':{'s':{'a':['s','x'],'b':['s','y']}}}
        seeds=select_seeds(library(),target['alphabet'],'learned_table',0)
        with tempfile.TemporaryDirectory() as directory:
            result,records,boundary=learn_in_process(target,P,seeds,Path(directory))
        self.assertEqual(boundary['teacher_equivalence_calls'],0)
        self.assertEqual(boundary['bootstrap_fields'],['alphabet','protocol','seeds'])
        self.assertEqual(len(boundary['learner_working_copy']),6)
        self.assertEqual(result['input_symbols'],sum(len(r['word']) for r in records))
        self.assertTrue(equivalence(target,result['model'])['equivalent'])


if __name__=='__main__':unittest.main()
