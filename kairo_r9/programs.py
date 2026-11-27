"""Tagged existing languages; no truth labels choose the available backends."""
from dataclasses import dataclass
from functools import lru_cache

from Kairo_Discovery_Lab_R5_Endogenous_Explanations.kairo_r5.synthesis import machine_grammar
from kairo_r6a.programs import ORIGIN
from kairo_r6b.language import compile_language
from kairo_r7.programs import all_programs

FAMILIES=('mealy','composed','boolean')


@dataclass(frozen=True)
class Mealy:
    outputs:tuple
    transitions:tuple

    def run(self,exp,state=ORIGIN):
        memory=0 if exp.resets else state[0]
        rows=[]
        for action in exp.actions:
            index=2*memory+action
            rows.append((self.outputs[index],)*exp.reads)
            memory=self.transitions[index]
        return tuple(rows),(memory,0,0,0)


@dataclass(frozen=True)
class Tagged:
    family:str
    model:object
    key:tuple

    def run(self,exp,state=ORIGIN):
        return self.model.run(exp,state)


@lru_cache(maxsize=1)
def language():
    programs=[]
    for states in (1,2,3):
        for h in machine_grammar(states,minimal_only=True):
            model=Mealy(h.outputs,h.transitions)
            programs.append(Tagged('mealy',model,('mealy',h.transitions,h.outputs)))
    for model in compile_language(3):
        key=('composed',model.outputs,model.transitions,model.context_mask,model.sensor_mask,model.reset_mode)
        programs.append(Tagged('composed',model,key))
    for model in all_programs():
        programs.append(Tagged('boolean',model,('boolean',model.update,model.output)))
    return tuple(sorted(programs,key=lambda p:p.key))


def validate_record(exp,obs):
    if any(type(v) is not int for v in (exp.resets,exp.waits,exp.reads,*exp.actions)):
        raise ValueError('controls must be integer values, not booleans')
    if len(obs)!=len(exp.actions) or any(len(row)!=exp.reads or any(type(v) is not int or v not in (0,1) for v in row) for row in obs):
        raise ValueError('observations must match experiment shape with binary integer values')


def audit(records,families=FAMILIES):
    families=tuple(families)
    if not families or any(f not in FAMILIES for f in families):
        raise ValueError('unknown or empty family set')
    records=[(exp,tuple(tuple(row) for row in obs)) for exp,obs in records]
    for exp,obs in records:
        validate_record(exp,obs)
    survivors=[]
    checks=tested=0
    for program in language():
        if program.family not in families:
            continue
        tested+=1
        state=ORIGIN
        for exp,obs in records:
            actual,state=program.run(exp,state)
            checks+=len(exp.actions)
            if actual!=obs:
                break
        else:
            survivors.append((program,state))
    return survivors,{'programs_tested':tested,'action_predictions':checks}
