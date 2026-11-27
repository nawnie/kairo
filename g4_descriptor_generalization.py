import json,random
from pathlib import Path
ROOT=Path(__file__).resolve().parent; OUT=ROOT/"results"/"g4_descriptor_generalization"
class DescriptorLearner:
    def __init__(self): self.memory={}; self.conflicts=set()
    def observe(self,descriptor,path):
        prior=self.memory.get(descriptor)
        if prior is not None and prior!=tuple(path): self.conflicts.add(descriptor)
        else: self.memory[descriptor]=tuple(path)
    def replay(self,descriptor): return None if descriptor in self.conflicts else self.memory.get(descriptor)
def main():
    paths={"left":("L",),"right":("R",)}; train=[{"context":f"train_{i}","descriptor":("mode",m),"path":paths[m]} for i,m in enumerate(("left","right","left","right"))]; held=[{"context":f"held_{i}","descriptor":("mode",m),"path":paths[m]} for i,m in enumerate(("right","left","right","left"))]; learner=DescriptorLearner()
    for x in train: learner.observe(x["descriptor"],x["path"])
    predictions=[{"context":x["context"],"descriptor":x["descriptor"],"replayed":learner.replay(x["descriptor"]),"acquired":False} for x in held]; learner.observe(("mode","conflict"),("L",)); learner.observe(("mode","conflict"),("R",)); predictions.append({"context":"conflict_unseen","descriptor":("mode","conflict"),"replayed":learner.replay(("mode","conflict")),"acquired":False})
    OUT.mkdir(parents=True,exist_ok=True); (OUT/"PUBLIC_RESULT.json").write_text(json.dumps({"schema":"kairo.g4.descriptor.public.v1","train":train,"heldout":held,"predictions":predictions,"explicit_context_key_used":False},indent=2)+"\n"); (OUT/"PRIVATE_EXPECTATIONS.json").write_text(json.dumps({"heldout":held,"conflict_expected":None},indent=2)+"\n"); print(json.dumps({"train":len(train),"heldout":len(held),"predictions":len(predictions),"explicit_context_key_used":False},sort_keys=True))
if __name__=="__main__":main()
