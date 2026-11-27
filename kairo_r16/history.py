"""Plan proposals from acquired artifacts, never private environment tables."""
from kairo_r11.model import Model
from kairo_r15.client import digest
from kairo_r15.planner import plan


class History:
    def __init__(self, limit):
        self.limit=limit;self.artifacts=[]

    def add(self, artifact):
        if not artifact or artifact['model'] is None:return
        key=digest(artifact['model'])
        self.artifacts=[a for a in self.artifacts if digest(a['model'])!=key]
        self.artifacts.append(artifact)
        self.artifacts=self.artifacts[-self.limit:]

    def candidates(self, current, goal, budget):
        proposals={}
        for artifact in self.artifacts:
            if digest(artifact['model'])==digest(current['model']):continue
            word=plan(Model.from_dict(artifact['model']),goal,budget)
            if word is not None and word:
                proposals.setdefault(tuple(word),[]).append(digest(artifact))
        return [{'word':list(word),'source_learning_hashes':sorted(hashes)}
            for word,hashes in sorted(proposals.items(),key=lambda item:(len(item[0]),item[0]))]

    def hashes(self):return [digest(a) for a in self.artifacts]
