import json
from zeroduel.field_net import run
if __name__=="__main__":
    cases=[(32,(8,16,32,16,8),.15,128,True,True),
           (64,(8,16,32,64,32,16,8),.1,128,True,True),
           (128,(128,),.1,128,False,False),
           (128,(8,16,32,64,128,64,32,16,8),.1,128,True,True),
           (128,(128,128),.25,64,True,True),
           (256,(256,),.10,128,False,False)]
    for n,trace,loss,cap,correlated,split in cases:
        for seed in (1,2) if len(trace)==1 and n==128 else (1,):
            for mode in ("raw","stripe","adaptive") if n==128 and len(trace)>2 else ("raw","stripe"):
                print(json.dumps(run(n=n,trace=trace,loss=loss,cap=cap,correlated=correlated,split=split,seed=seed,mode=mode),sort_keys=True),flush=True)
