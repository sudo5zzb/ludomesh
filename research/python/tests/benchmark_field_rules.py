"""Reproduce exact CPU baseline of v0.7 work in progress. No network."""
import json,random,time,tracemalloc,statistics
from zeroduel.effect_field import Actor,partial,merge,evaluate,naive
from zeroduel.field_rules import tiled

def benchmark(n,side,occupied,radius,seed):
    rng=random.Random(seed)
    actors=[Actor(i%2,rng.randrange(occupied),rng.randrange(occupied),
                  rng.randrange(radius+1),rng.randrange(1,11),rng.randrange(2))
            for i in range(n)]
    def field():
        return evaluate(actors,side,merge(partial(actors[i:i+8],side) for i in range(0,n,8)))
    expected=naive(actors)
    indexed,candidates=tiled(actors,side)
    assert expected==indexed==field()
    result=dict(n=n,side=side,occupied=occupied,radius_max=radius,seed=seed,
                naive_pairs=n*n,tiled_candidates=candidates,exact=True)
    for name,fn in [("naive",lambda:naive(actors)),("tile",lambda:tiled(actors,side)[0]),("field",field)]:
        times=[]
        for _ in range(3):
            t=time.perf_counter()
            assert fn()==expected
            times.append((time.perf_counter()-t)*1000)
        tracemalloc.start()
        assert fn()==expected
        _,peak=tracemalloc.get_traced_memory()
        tracemalloc.stop()
        result[name+"_median_ms"]=round(statistics.median(times),3)
        result[name+"_incremental_peak_bytes"]=peak
    return result

if __name__=="__main__":
    for n in (128,512,2048):
        for s,o,r in [(32,8,9),(128,128,3),(128,128,16)]:
            print(json.dumps(benchmark(n,s,o,r,7),sort_keys=True),flush=True)
