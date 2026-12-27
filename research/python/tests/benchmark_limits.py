"""Extra tests for hard bandwidth cap and permanent path failure."""
import json
from zeroduel.swarm_sim import run
if __name__=="__main__":
    for mode in ("mesh","adaptive","tree","budget","budget2"):
        print(json.dumps(dict(scenario="64KiB_per_s_25pct_burst",**run(mode=mode,frames=120,loss=.25,burst=True,upload_kib=64)),sort_keys=True),flush=True)
    for mode in ("mesh","adaptive"):
        print(json.dumps(dict(scenario="five_edges_fail",**run(mode=mode,frames=100,loss=.15,edge_failure=True)),sort_keys=True),flush=True)
