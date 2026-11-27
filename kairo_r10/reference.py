"""Independent interval fitting by sorted labeled values and integer simulation."""

NAMES=('actions','since_reset','zero','one','reads','waits','resets')


def events(records):
    counts=[0]*7
    samples=[]
    for exp,observed in records:
        counts[5]+=exp.waits
        counts[6]+=exp.resets
        if exp.resets: counts[1]=0
        for action,row in zip(exp.actions,observed):
            for y in row:
                samples.append((action,tuple(counts),y))
                counts[4]+=1
            counts[0]+=1
            counts[1]+=1
            counts[2+action]+=1
    return samples,dict(zip(NAMES,counts))


def fit(records):
    samples,counts=events(records)
    result=[]
    for position,name in enumerate(NAMES):
        for code in range(4):
            base=(code//2,code%2)
            zeros=[v[position] for a,v,y in samples if y==base[a]]
            ones=[v[position] for a,v,y in samples if y!=base[a]]
            if zeros and ones and max(zeros)<min(ones):
                result.append({'feature':name,'base':list(base),'threshold_min':max(zeros)+1,'threshold_max':min(ones)})
    return result,counts


def predict(model,threshold,exp,counters):
    count=[counters[n] for n in NAMES]
    count[5]+=exp.waits
    count[6]+=exp.resets
    if exp.resets: count[1]=0
    position=NAMES.index(model['feature'])
    result=[]
    for action in exp.actions:
        row=[]
        for _ in range(exp.reads):
            bit=model['base'][action]
            if count[position]>=threshold: bit=1-bit
            row.append(bit)
            count[4]+=1
        count[0]+=1
        count[1]+=1
        count[2+action]+=1
        result.append(tuple(row))
    return tuple(result)
