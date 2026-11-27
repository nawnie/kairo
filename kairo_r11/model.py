"""Portable learned symbolic Mealy model, with no environment implementation."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Model:
    alphabet:tuple
    transitions:tuple

    def run(self,word):
        state=0;outputs=[]
        for symbol in word:
            index=self.alphabet.index(symbol)
            state,output=self.transitions[state][index]
            outputs.append(output)
        return tuple(outputs)

    def to_dict(self):
        return {'schema':'kairo.symbolic-mealy.v1','alphabet':list(self.alphabet),
                'transitions':[[[target,output] for target,output in row] for row in self.transitions]}

    @classmethod
    def from_dict(cls,value):
        if value.get('schema')!='kairo.symbolic-mealy.v1': raise ValueError('unknown model schema')
        alphabet=tuple(value['alphabet']);rows=value['transitions']
        if not alphabet or len(set(alphabet))!=len(alphabet) or any(type(a) is not str for a in alphabet) or not rows:
            raise ValueError('invalid alphabet or states')
        for row in rows:
            if len(row)!=len(alphabet): raise ValueError('non-total model')
            for target,output in row:
                if type(target) is not int or not 0<=target<len(rows) or type(output) is not str:
                    raise ValueError('invalid transition')
        return cls(alphabet,tuple(tuple((target,output) for target,output in row) for row in rows))
