"""Explicit fixed-tick additive combat contract; ordered effects remain separate.

The frozen Actor positions and membership are part of the tick's input.
Only raw damage and healing sums are reduced. Clamp once per simultaneous tick.
This rule is *not* equivalent to processing ordered hits and heals individually.
"""
from collections import defaultdict
from .effect_field import partial, merge, evaluate, naive

MAX_POWER=65535
MAX_ACTORS=65535
MAX_TOTAL=MAX_POWER*MAX_ACTORS

def validate(actors, side):
    if not 1<=side<=256 or len(actors)>MAX_ACTORS:
        raise ValueError("field dimensions")
    for a in actors:
        if not (type(a.power) is int and 0<=a.power<=MAX_POWER
                and type(a.radius) is int and 0<=a.radius<side
                and a.team in (0,1) and a.kind in (0,1)
                and type(a.x) is int and type(a.y) is int
                and 0<=a.x<side and 0<=a.y<side):
            raise ValueError("invalid tick input")

def tiled(actors, side, tile=8):
    """Exact source index; candidate enumeration only in intersecting tiles."""
    if tile<1: raise ValueError("tile")
    groups=defaultdict(list)
    for i,a in enumerate(actors): groups[a.x//tile,a.y//tile].append(i)
    vals=[[0,0] for _ in actors]
    candidates=0
    for a in actors:
        lx=max(0,a.x-a.radius); hx=min(side-1,a.x+a.radius)
        ly=max(0,a.y-a.radius); hy=min(side-1,a.y+a.radius)
        for ty in range(ly//tile,hy//tile+1):
            for tx in range(lx//tile,hx//tile+1):
                for i in groups.get((tx,ty),()):
                    candidates+=1
                    b=actors[i]
                    if not (lx<=b.x<=hx and ly<=b.y<=hy): continue
                    if a.kind==0 and a.team!=b.team: vals[i][0]+=a.power
                    elif a.kind==1 and a.team==b.team: vals[i][1]+=a.power
    return tuple(map(tuple,vals)),candidates

def apply_tick(hp, pair, max_hp=10000):
    damage,heal=pair
    if not (0<=hp<=max_hp and 0<=damage<=MAX_TOTAL and 0<=heal<=MAX_TOTAL):
        raise ValueError("state or accumulator bounds")
    return max(0,min(max_hp,hp-damage+heal))

def apply_ordered(hp, events, max_hp=10000):
    """Ordered signed delta reference; don't route through sum reduction."""
    trace=[]
    for delta in events:
        hp=max(0,min(max_hp,hp+delta))
        trace.append(hp)
    return hp,tuple(trace)

def field_tick(actors, side, hp, max_hp=10000, group=8):
    validate(actors,side)
    if len(hp)!=len(actors) or group<=0: raise ValueError("tick shape")
    field=merge(partial(actors[i:i+group],side) for i in range(0,len(actors),group))
    pairs=evaluate(actors,side,field)
    return tuple(apply_tick(h,p,max_hp) for h,p in zip(hp,pairs)),pairs

def reference_tick(actors,side,hp,max_hp=10000):
    validate(actors,side)
    if len(hp)!=len(actors): raise ValueError("tick shape")
    pairs=naive(actors)
    return tuple(apply_tick(h,p,max_hp) for h,p in zip(hp,pairs)),pairs
