import hashlib,json
from collections import Counter
from pathlib import Path

class PipelineWorkflow:
    def __init__(self,root,case):
        self.root=Path(root).resolve(); self.root.mkdir(parents=True,exist_ok=False); self.path=self.root/'state.json'
        self.case=case; self.bindings=case['bindings']; self.active=False; self.staged=None; self.checked=False; self.released=False
        self.meters=Counter({k:0 for k in ('actions','resets','opens','closes','writes','publishes','reloads','rollbacks','validations')})
        self._write(case['baseline']); self.baseline_bytes=self.path.read_bytes()
    def _write(self,v): self.path.write_text(json.dumps(v,sort_keys=True,indent=2)+'\n',encoding='utf-8'); self.meters['writes']+=1
    def _read(self): return json.loads(self.path.read_text(encoding='utf-8'))
    def close(self):
        if self.active: self.active=False; self.staged=None; self.checked=False; self.released=False; self.meters['closes']+=1
    def reset(self): self.close(); self.path.write_bytes(self.baseline_bytes); self.meters['resets']+=1
    def persisted(self): return self._read()
    def snapshot(self): return {'open':self.active,'draft':self.staged,'validated':self.checked,'published':self.released,'local':self.staged if self.staged is not None else self.persisted(),'persisted':self.persisted()}
    def disk_hash(self): return hashlib.sha256(self.path.read_bytes()).hexdigest()
    def step(self,action):
        op=self.bindings[action]; self.meters['actions']+=1
        if op=='start':
            if self.active:return 'already_started'
            self.active=True; self.meters['opens']+=1; return 'pipeline_started'
        if op=='stop':
            if not self.active:return 'already_stopped'
            self.close(); return 'pipeline_stopped'
        if not self.active:return 'pipeline_required'
        if op=='stage': self.staged=self.case['draft']; self.checked=False; self.released=False; return 'config_staged'
        if op=='check':
            if self.staged is None:return 'stage_required'
            self.checked=self.staged==self.case['draft']; self.meters['validations']+=1; return 'check_passed' if self.checked else 'check_failed'
        if op=='release':
            if self.staged is None or not self.checked:return 'checked_config_required'
            self._write(self.staged); self.released=True; self.meters['publishes']+=1; return 'released'
        if op=='refresh': self.staged=self.persisted(); self.checked=False; self.released=self.staged==self.case['draft']; self.meters['reloads']+=1; return 'refreshed'
        if op=='revert': self.staged=None; self.checked=False; self.released=False; self.meters['rollbacks']+=1; return 'reverted'
        if op=='audit':
            local=self.staged if self.staged is not None else self.persisted(); persisted=self.persisted()
            if local==self.case['draft'] and persisted==self.case['baseline']: return 'staged_audited'
            if local==persisted==self.case['draft']: return 'released_audited'
            if local==persisted==self.case['baseline']: return 'baseline_audited'
            return 'unexpected_state'
        raise ValueError(op)

def inspect_artifact(path,case):
    value=json.loads(Path(path).read_text(encoding='utf-8')); return {'value':value,'sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest(),'matches':value==case['final_expected'],'valid_json':True}
