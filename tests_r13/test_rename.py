import copy
import unittest
from kairo_r11.reference import execute
from kairo_r13.robustness import rename


class RenameTests(unittest.TestCase):
    def fixture(self):
        cases=[{'id':'x','model':{'initial':'s','alphabet':['a','b'],'transitions':{
            's':{'a':['t','yes'],'b':['s','no']},'t':{'a':['s','no'],'b':['t','yes']}}}}]
        library={'donors':[{'alphabet':['a','b'],'access_words':[['a','b']],
                           'distinguishing_suffixes':[['b','a']]}]}
        return cases,library

    def test_bijection_preserves_behavior_and_library_word_meaning(self):
        cases,library=self.fixture();new,lib,mapping,count=rename(cases,library,13101)
        self.assertEqual(len(set(mapping.values())),len(mapping))
        self.assertEqual(execute(cases[0]['model'],('a','b','a')),
                         execute(new[0]['model'],tuple(mapping[a] for a in ('a','b','a'))))
        self.assertEqual(lib['donors'][0]['access_words'],[[mapping['a'],mapping['b']]])
        self.assertEqual(count,100)

    def test_relabel_does_not_mutate_retained_artifacts(self):
        cases,library=self.fixture();old=copy.deepcopy((cases,library))
        first=rename(cases,library,13102);second=rename(cases,library,13102)
        self.assertEqual(first,second);self.assertEqual((cases,library),old)


if __name__=='__main__':unittest.main()
