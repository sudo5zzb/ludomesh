"""Scale sweep, using real local command signatures and regional certificate verification."""
import json
from zeroduel.constellation_sim import run
if __name__=="__main__":
    for n in (32,64,128,256,512,1024):
        frames=32 if n<=256 else 24
        result=run(n=n,size=8,frames=frames,seed=4,loss=.1,cap=128,correlated=True)
        print(json.dumps(dict(scenario="scale",**result),sort_keys=True),flush=True)
    for n in (32,64,128):
        result=run(n=n,size=8,frames=32,seed=5,loss=.25,cap=64,correlated=True,cluster=True)
        print(json.dumps(dict(scenario="weak_split",**result),sort_keys=True),flush=True)
