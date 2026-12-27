"""Deterministic interaction-aware cell planning (offline study, not live repartition).
Weight represents known interaction intensity, not guessed geography.
"""
import collections,random
def cell_plan(n,weights,cap=8):
    neighbors=collections.defaultdict(dict)
    for (a,b),w in weights.items():
        if a!=b:neighbors[a][b]=w;neighbors[b][a]=w
    remaining=set(range(n));cells=[]
    while remaining:
        out=[max(remaining,key=lambda u:(sum(w for v,w in neighbors[u].items() if v in remaining),-u))]
        remaining.remove(out[0])
        while remaining and len(out)<cap:
            p=max(remaining,key=lambda u:(sum(neighbors[u].get(v,0) for v in out),-u))
            out.append(p);remaining.remove(p)
        cells.append(tuple(sorted(out)))
    return cells

def quality(cells,weights):
    parent={i:z for z,cell in enumerate(cells) for i in cell}
    total=sum(weights.values());internal=sum(w for (a,b),w in weights.items() if parent[a]==parent[b])
    return dict(internal_weight=internal,total_weight=total,local_ratio=internal/total if total else 0,
                max_cell=max(map(len,cells)),num_cells=len(cells))

def study(n=128,cap=8,seed=1):
    rng=random.Random(seed);ids=list(range(n));rng.shuffle(ids);actual={id:j//cap for j,id in enumerate(ids)}
    sparse={}
    for i in range(n):
        for j in range(i+1,n):
            if actual[i]==actual[j]:sparse[i,j]=10
            elif rng.random()<.025:sparse[i,j]=1
    naive=[tuple(range(i,min(i+cap,n))) for i in range(0,n,cap)]
    uniform={(i,j):1 for i in range(n) for j in range(i+1,n)}
    return {"localized_naive":quality(naive,sparse),"localized_planned":quality(cell_plan(n,sparse,cap),sparse),
            "fully_interacting_hotspot":quality(cell_plan(n,uniform,cap),uniform)}

if __name__=="__main__":
    import json
    print(json.dumps(study(),sort_keys=True))
