"""Exact spatial field reduction for additive axis-aligned area effects.
Does not change the damage rule. Not a solution for non-additive per-target interactions.
"""
from dataclasses import dataclass
import collections,random,time,json

@dataclass(frozen=True)
class Actor:
    team:int;x:int;y:int;radius:int;power:int;kind:int # kind 0 attacks enemies, 1 heals allies

def partial(actors,side):
    # Sparse integer difference grid, per team & effect kind.
    out=collections.Counter()
    for a in actors:
        if a.team not in (0,1) or a.kind not in (0,1) or a.radius<0 or not (0<=a.x<side and 0<=a.y<side):raise ValueError("actor")
        lo_x=max(0,a.x-a.radius);hi_x=min(side,a.x+a.radius+1)
        lo_y=max(0,a.y-a.radius);hi_y=min(side,a.y+a.radius+1)
        for x,y,p in ((lo_x,lo_y,a.power),(hi_x,lo_y,-a.power),(lo_x,hi_y,-a.power),(hi_x,hi_y,a.power)):
            if x<side and y<side:out[(a.team,a.kind,x,y)]+=p
    return {k:v for k,v in out.items() if v}

def merge(parts):
    total=collections.Counter()
    for p in parts:total.update(p)
    return {k:v for k,v in total.items() if v}

def evaluate(actors,side,field):
    grids=[[[0]*side for _ in range(side)] for _ in range(4)]
    for (team,kind,x,y),v in field.items():grids[team*2+kind][y][x]+=v
    # 2-D prefix sum reconstructs exact additive square effect for all target positions.
    for g in grids:
        for y in range(side):
            for x in range(side):
                g[y][x]+=(g[y-1][x] if y else 0)+(g[y][x-1] if x else 0)-(g[y-1][x-1] if x and y else 0)
    return tuple((grids[(1-a.team)*2][a.y][a.x],grids[a.team*2+1][a.y][a.x]) for a in actors)

def naive(actors):
    result=[]
    for target in actors:
        damage=0;heal=0
        for source in actors:
            if abs(source.x-target.x)>source.radius or abs(source.y-target.y)>source.radius:continue
            if source.kind==0 and source.team!=target.team:damage+=source.power
            elif source.kind==1 and source.team==target.team:heal+=source.power
        result.append((damage,heal))
    return tuple(result)

def benchmark(n,seed=7,side=32):
    r=random.Random(seed)
    # All actors gathered in one small field; effect rectangles overlap heavily.
    actors=[Actor(i%2,r.randrange(12,20),r.randrange(12,20),r.randrange(2,10),1+r.randrange(10),r.randrange(2)) for i in range(n)]
    t=time.perf_counter();parts=[partial(actors[i:i+8],side) for i in range(0,n,8)]
    field=merge(parts);out=evaluate(actors,side,field);fast=time.perf_counter()-t
    t=time.perf_counter();expected=naive(actors);slow=time.perf_counter()-t
    assert out==expected
    return dict(actors=n,cell_partitions=len(parts),grid_side=side,local_delta_entries=sum(len(p) for p in parts),
                merged_nonzero_entries=len(field),raw_pair_checks=n*n,exact_equal=True,
                field_wall_ms=round(fast*1000,3),naive_wall_ms=round(slow*1000,3),speed_ratio=round(slow/max(fast,1e-9),1))
if __name__=="__main__":
    for n in (128,512,2048,4096):
        print(json.dumps(benchmark(n),sort_keys=True),flush=True)
