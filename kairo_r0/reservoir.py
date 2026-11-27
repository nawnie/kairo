"""Small deterministic CPU echo-state readout for the isolated R0 lane."""
from __future__ import annotations
import json, math
from dataclasses import dataclass
from .temporal import _solve

def _features(state, value):
    return [1.0, float(value), *state, *(x*x for x in state)]

@dataclass
class ReservoirReadout:
    size: int = 32; leak: float = .35; seed: int = 11; ridge: float = 1e-5
    weights: list[list[float]] | None = None
    w_res: list[list[float]] | None = None
    w_in: list[float] | None = None

    def _init(self):
        x = self.seed & 0x7fffffff
        def rnd():
            nonlocal x; x = (1103515245*x + 12345) & 0x7fffffff; return x/0x7fffffff*2-1
        self.w_res = [[(rnd() if (i*17+j*31+self.seed)%5==0 else 0.0)/2 for j in range(self.size)] for i in range(self.size)]
        self.w_in = [rnd() for _ in range(self.size)]

    def states(self, sequence):
        if self.w_res is None: self._init()
        state = [0.0]*self.size; out=[]
        for value in sequence:
            state = [(1-self.leak)*old + self.leak*math.tanh(sum(w*z for w,z in zip(row,state))+wi*value) for old,row,wi in zip(state,self.w_res,self.w_in)]
            out.append((list(state), float(value)))
        return out

    def fit(self, sequence, targets, washout=32):
        rows=[_features(s,v) for s,v in self.states(sequence)]
        rows=rows[washout:]; ys=[float(v) for v in targets[washout:]]
        n=len(rows[0]); gram=[[0.0]*n for _ in range(n)]; rhs=[[0.0] for _ in range(n)]
        for row,y in zip(rows,ys):
            for i,a in enumerate(row):
                rhs[i][0]+=a*y
                for j,b in enumerate(row): gram[i][j]+=a*b
        coef=_solve(gram,[r[0] for r in rhs],self.ridge); self.weights=[coef]; return self

    def predict_sequence(self, sequence, washout=0):
        if self.weights is None: raise RuntimeError('unfitted')
        result=[]
        for state,value in self.states(sequence)[washout:]: result.append(sum(a*b for a,b in zip(self.weights[0],_features(state,value))))
        return result

    def to_json(self): return {'size':self.size,'leak':self.leak,'seed':self.seed,'ridge':self.ridge,'weights':self.weights,'w_res':self.w_res,'w_in':self.w_in}
    @classmethod
    def from_json(cls,v): return cls(v['size'],v['leak'],v['seed'],v['ridge'],v['weights'],v['w_res'],v['w_in'])

