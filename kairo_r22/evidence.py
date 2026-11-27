"""Domain-neutral evidence reuse with explicit current negative evidence."""
from kairo_r19.client import satisfies
from kairo_r21.evidence import Ledger


class EvidenceLedger(Ledger):
    def raw_count(self,word):
        return None if self.macro is None else super().raw_count(word)

    def facts(self):
        return {} if self.macro is None else super().facts()

    def profile(self):
        value=super().profile()
        if self.macro is None:value['scope']='No domain projection requested; full reset traces retain evidence.'
        return value

    def candidates(self,goal,budget):
        rows=super().candidates(goal,budget)
        for row in rows:
            current=self.prefixes.get(tuple(row['word']))
            row['current_record_id']=current[1] if current else None
            row['evidence_rank']=0 if current and satisfies(goal,current[0]) else 2 if current else 1
            row['current_evidence']='supported' if row['evidence_rank']==0 else 'refuted' if row['evidence_rank']==2 else 'unobserved'
        return sorted(rows,key=lambda r:(r['evidence_rank'],len(r['word']),tuple(r['word'])))
