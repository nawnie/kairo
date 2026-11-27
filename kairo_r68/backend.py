import hashlib,json
from collections import Counter
from pathlib import Path
class GraphWorkflow:
 def __init__(self,root,case):
  self.root=Path(root).resolve(); self.root.mkdir(parents=True,exist_ok=False); self.path=self.root/'state.json'; self.case=case; self.bindings=case['bindings']; self.node='root'; self.pathway=[]; self.committed=False; self.meters=Counter({k:0 for k in ('actions','resets','opens','closes','writes','publishes','reloads','rollbacks','validations')}); self._write(self.snapshot()); self.baseline_bytes=self.path.read_bytes()
 def _write(self,v): self.path.write_text(json.dumps(v,sort_keys=True,indent=2)+'\n'); self.meters['writes']+=1
 def _read(self): return json.loads(self.path.read_text())
 def close(self): self.node='closed'; self.meters['closes']+=1
 def reset(self): self.path.write_bytes(self.baseline_bytes); self.node='root'; self.pathway=[]; self.committed=False; self.meters['resets']+=1
 def persisted(self): return self._read()
 def snapshot(self): return {'node':self.node,'pathway':self.pathway,'committed':self.committed}
 def disk_hash(self): return hashlib.sha256(self.path.read_bytes()).hexdigest()
 def step(self,a):
  op=self.bindings[a]; self.meters['actions']+=1
  if self.node=='closed': return 'graph_closed'
  if op=='begin': self.node='root'; return 'begun'
  if op=='left':
   if self.node=='root': self.node='left'; self.pathway=['L']
   elif self.node=='left': self.node='left_leaf'
   return 'left_taken'
  if op=='right':
   if self.node=='root': self.node='right'; self.pathway=['R']
   elif self.node=='right': self.node='right_leaf'
   return 'right_taken'
  if op=='merge':
   self.node='merged' if self.node in ('left_leaf','right_leaf') else 'invalid_merge'; return 'merged' if self.node=='merged' else 'merge_rejected'
  if op=='commit':
   self.committed=self.node=='merged'; self._write(self.snapshot()); self.meters['publishes']+=1; return 'committed' if self.committed else 'commit_rejected'
  if op=='inspect': return 'path_verified' if self.pathway==self.case['expected_path'] else 'path_unverified'
  if op=='reopen': self.node=self.persisted().get('node','root'); self.pathway=list(self.persisted().get('pathway',[])); self.committed=bool(self.persisted().get('committed')); return 'reopened'
  if op=='close': self.close(); return 'graph_closed'
  raise ValueError(op)
 def persisted(self): return self._read()
def inspect_artifact(path,case):
 v=json.loads(Path(path).read_text()); return {'value':v,'sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest(),'matches':v==case['final_expected'],'valid_json':True}
