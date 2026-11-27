from __future__ import annotations
import math

def _rng(seed):
    state = seed & 0xffffffff
    while True:
        state = (1664525 * state + 1013904223) & 0xffffffff
        yield state / 0xffffffff

def _solve(a, b, ridge=1e-5):
    n=len(a); m=[[float(a[i][j])+(ridge if i==j else 0.0) for j in range(n)]+[float(b[i])] for i in range(n)]
    for c in range(n):
        p=max(range(c,n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-12: raise ValueError('singular readout system')
        m[c],m[p]=m[p],m[c]; s=m[c][c]; m[c]=[v/s for v in m[c]]
        for r in range(n):
            if r != c and m[r][c]:
                f=m[r][c]; m[r]=[x-f*y for x,y in zip(m[r],m[c])]
    return [m[i][-1] for i in range(n)]

class ReservoirReadout:
    """x_t=(1-leak)x_prev+leak*tanh(W_res*x_prev+W_in*u_t+b)."""
    def __init__(self,size=24,leak=.4,density=.2,seed=5801,ridge=1e-5):
        self.size=size; self.leak=leak; self.density=density; self.seed=seed; self.ridge=ridge; self.state=[0.0]*size
        g=_rng(seed); self.input_weights=[next(g)-.5 for _ in range(size)]; self.bias=[next(g)*.2-.1 for _ in range(size)]
        self.recurrent=[[(next(g)*2-1)*.55 if next(g)<density else 0.0 for _ in range(size)] for _ in range(size)]
        self.weights=None
    def _step(self,value):
        old=self.state
        self.state=[(1-self.leak)*old[i]+self.leak*math.tanh(sum(w*z for w,z in zip(row,old))+self.input_weights[i]*value+self.bias[i]) for i,row in enumerate(self.recurrent)]
        return [1.0]+list(self.state)
    def fit(self,sequence,targets,washout=16):
        self.state=[0.0]*self.size; rows=[]
        for i,v in enumerate(sequence):
            x=self._step(v)
            if i>=washout: rows.append((x,float(targets[i])))
        n=self.size+1; gram=[[0.0]*n for _ in range(n)]; rhs=[0.0]*n
        for row,y in rows:
            for i,a in enumerate(row):
                rhs[i]+=a*y
                for j,b in enumerate(row): gram[i][j]+=a*b
        self.weights=_solve(gram,rhs,self.ridge); return self
    def predict_sequence(self,sequence):
        if self.weights is None: raise RuntimeError('unfitted')
        self.state=[0.0]*self.size; out=[]
        for v in sequence:
            x=self._step(v); out.append(sum(a*b for a,b in zip(self.weights,x)))
        return out
    def to_json(self):
        return {'size':self.size,'leak':self.leak,'density':self.density,'seed':self.seed,'ridge':self.ridge,'input_weights':self.input_weights,'bias':self.bias,'recurrent':self.recurrent,'weights':self.weights}
    @classmethod
    def from_json(cls,v):
        x=cls(v['size'],v['leak'],v['density'],v['seed'],v['ridge']); x.input_weights=v['input_weights']; x.bias=v['bias']; x.recurrent=v['recurrent']; x.weights=v['weights']; return x
