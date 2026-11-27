"""Reuse experiments, never prior environment response labels."""
import random
from kairo_r11.learn import Learner,order

POLICIES=('cold','learned_suffixes','learned_table','random_table')


def select_seeds(library,alphabet,policy,control_seed):
    if policy not in POLICIES: raise ValueError('unknown transfer policy')
    symbols=set(alphabet);access=set();suffixes=set();selected=[]
    if policy!='cold':
        for donor in library['donors']:
            other=set(donor['alphabet'])
            overlap=len(symbols&other)/len(symbols|other)
            if overlap<0.5:continue
            selected.append(donor['learning_sha256'])
            access.update(tuple(w) for w in donor['access_words'] if w and set(w)<=symbols)
            suffixes.update(tuple(w) for w in donor['distinguishing_suffixes'] if len(w)>1 and set(w)<=symbols)
    access=order(access)[:64] if policy in ('learned_table','random_table') else []
    suffixes=order(suffixes)[:32]
    requested={'access':len(access),'suffixes':len(suffixes)}
    if policy=='random_table':
        rng=random.Random(control_seed);choices=tuple(sorted(symbols))
        access=[tuple(rng.choice(choices) for _ in w) for w in access]
        suffixes=[tuple(rng.choice(choices) for _ in w) for w in suffixes]
    return {'policy':policy,'donor_hashes':selected,'access_words':order(set(access)),
            'suffixes':order(set(suffixes)),'requested_shape_counts':requested}


class TransferLearner(Learner):
    def __init__(self,alphabet,query,protocol,seeds):
        super().__init__(alphabet,query,protocol)
        if seeds['policy'] not in POLICIES: raise ValueError('unknown policy')
        for word in seeds['access_words']:
            word=tuple(word)
            if not word or any(a not in self.alphabet for a in word): raise ValueError('incompatible access word')
            self.prefixes.update(word[:n] for n in range(len(word)+1))
        for word in seeds['suffixes']:
            word=tuple(word)
            if not word or any(a not in self.alphabet for a in word): raise ValueError('incompatible suffix')
            self.suffixes.add(word)
        self.events.append({'type':'transfer_initialization','policy':seeds['policy'],
            'seed_access_words':len(seeds['access_words']),'seed_suffixes':len(seeds['suffixes']),
            'prefix_closed_size':len(self.prefixes),'prior_response_labels_reused':0})
