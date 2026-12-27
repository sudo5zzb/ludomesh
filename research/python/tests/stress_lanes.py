"""Reproduce the 140 stress trials. Run from project root with PYTHONPATH=.:tests."""
import json
from test_lanes import run_lanes

if __name__=="__main__":
    groups=[(0,False,False,False),(.1,False,False,False),(.25,False,False,False),
            (.1,True,False,False),(.25,True,False,False),(0,True,True,False),(.1,True,False,True)]
    for loss,jitter,burst,stun in groups:
        for seed in range(1,21):
            print(json.dumps(run_lanes(seed=seed,loss=loss,jitter=jitter,burst=burst,stun=stun,duration=60),sort_keys=True),flush=True)
