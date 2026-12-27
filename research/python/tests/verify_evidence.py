"""Audit result files shipped with the candidate; doesn't rerun the network."""
import json
from pathlib import Path
from zeroduel.field_net import oracle
ROOT=Path(__file__).resolve().parent.parent
def rows(name):return [json.loads(s) for s in (ROOT/name).read_text().splitlines() if s.strip()]
def main():
    sim=rows("FIELD_NETWORK_RESULTS.jsonl")
    assert len(sim)==15
    assert all(r["complete"] and r["expected"]==r["committed"] and r["wrong"]==r["conflicts"]==r["view_final_errors"]==0 for r in sim)
    live=[]
    for n in (128,256):
        data=rows(f"FIELD_LIVE{n}_FAULT_RESULTS.jsonl");ps,summary=data[:-1],data[-1]
        expected=oracle(n,summary["trace"],11)
        assert len(ps)==n and len({p["seat"] for p in ps})==n
        for p in ps:
            assert p["view_hp"]==p["hp"] and p["view_pending"]==p["conflicts"]==0
            for e in range(1,len(summary["trace"])+1):
                pair,rr,hp=expected[e,p["seat"]]
                assert tuple(p["results"][str(e)])==pair
                assert p["pair_roots"][str(e)]==rr and p["hp_trace"][str(e)]==hp
        assert sum(p["udp_packets"] for p in ps)==summary["total_packets"]
        live.append(n)
    for file in ("FIELD_MANUAL_ROOM_RESULTS.jsonl","FIELD_MANUAL_STUN_RESULTS.jsonl"):
        data=rows(file);ps,summary=data[:-1],data[-1];n=summary["players"];expected=oracle(n,(8,n,8),11)
        for p in ps:
            for e in (1,2,3):
                _,rr,hp=expected[e,p["seat"]]
                assert p["pair_roots"][str(e)]==rr and p["hp_trace"][str(e)]==hp
        if "STUN" in file:assert summary["setup_stun_requests"]==n and summary["reflector_stopped_before_game"]
    region=rows("CONSTELLATION_4096_RESULT.json")[0]
    assert region["players"]==4096 and region["completed"] and region["world_root"]==region["reference_root"]
    assert region["certificates"]==region["expected_certificates"]
    assert region["local_inputs_delivered"]==region["local_inputs_expected"]
    c=region["conservation"];assert c["initial"]+c["produced"]==c["spent"]+c["balances"]+c["in_flight"]
    print(json.dumps(dict(field_sim_cases=len(sim),physical_process_cases=live,manual_room_cases=2,regional_nodes=4096,evidence_checks="passed")))
if __name__=="__main__":main()
