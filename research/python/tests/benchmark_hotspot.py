"""Deterministic same access-link traces and same epoch contribution/game semantics.
All outcomes are preserved; public keys are deterministic for simulation only.
"""
import json
from zeroduel.hotspot_sim import run
def trial(scenario,**kw):
    result=run(**kw)
    print(json.dumps(dict(scenario=scenario,**result),sort_keys=True),flush=True)
if __name__=="__main__":
    trace=(8,16,32,64,128,64,32,16,8)
    for mode in ("raw","flat_fast","stripe","tree_fast","adaptive"):
        trial("converge_split",mode=mode,n=128,trace=trace,seed=4,loss=.10,cap=128,correlated=True,split=True)
    for seed in (1,2,3):
        for mode in ("raw","stripe","tree_fast"):
            trial("dense_128",mode=mode,n=128,trace=(128,),seed=seed,loss=.10,cap=128,correlated=True)
    for mode in ("raw","stripe","stripe_cert","tree_fast","adaptive"):
        trial("dense_256",mode=mode,n=256,trace=(256,),seed=5,loss=.15,cap=128,correlated=True)
    for mode in ("raw","stripe","tree_fast"):
        trial("dense_128_64K",mode=mode,n=128,trace=(128,128),seed=5,loss=.25,cap=64,correlated=True)
    trial("visible_only",mode="raw",n=128,trace=trace,seed=4,loss=.10,cap=128,correlated=True,split=True,visible=True)
