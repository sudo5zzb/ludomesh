"""Matched deterministic network traces. Timings are virtual, app packets are real codecs.
Run from project root. All outcomes including failure are kept.
"""
import json,sys
from zeroduel.swarm_sim import run
SCENARIOS=[
 ("moderate",dict(loss=.1)),
 ("loss_burst",dict(loss=.25,burst=True)),
 ("slow_isolation",dict(loss=.15,slow=True,isolate=True)),
 ("20_reachable_links",dict(loss=.15,restricted=True)),
 ("partial_network",dict(loss=.15,partial=True)),
]
MODES=("mesh","sparse","tree","adaptive","hybrid")
if __name__=="__main__":
    for name,options in SCENARIOS:
        for seed in (1,2,3):
            for mode in MODES:
                result=run(mode=mode,frames=100,seed=seed,**options)
                print(json.dumps(dict(scenario=name,**result),sort_keys=True),flush=True)
