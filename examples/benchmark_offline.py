"""Offline fixture comparison. Not an AI model benchmark."""
from pathlib import Path
import copy
import json
import statistics
import tempfile
import time
from reliability_kit.core import Runner, fixture_worker, hash_bytes
from reliability_kit.demos import demo

def pct(values,p):
    values=sorted(values)
    return values[max(0,min(len(values)-1,int((len(values)-1)*p+0.5)))]

def benchmark(repetitions=10):
    def scenario(name):
        if name in ("large_decimal_boundary", "subdecimal_sum_boundary"):
            is_sum=name=="subdecimal_sum_boundary"
            source='{"items":[{"value":0.10000000000000001}]}' if is_sum else '{"amount":9007199254740993.0}'
            proposed='{"amount":0.1}' if is_sum else '{"amount":9007199254740992.0}'
            rule={"kind":"sum_input_items" if is_sum else "equals_input","input":"source.json","input_pointer":"/items" if is_sum else "/amount","output":"out.json","output_pointer":"/amount"}
            if is_sum:rule["item_pointer"]="/value"
            return {"inputs":{"source.json":source},"fixture":{"extract":[{"outputs":{"out.json":proposed}}]},"plan":{"version":1,"tasks":[{"id":"extract","instructions":"Exact synthetic source check","inputs":{"source.json":hash_bytes(source.encode())},"outputs":{"out.json":{"format":"json","schema":{"type":"object","properties":{"amount":{"type":"number"}},"required":["amount"]}}},"rules":[rule]}]}},False
        d=demo("invoice")
        original=d["fixture"]["extract"][0]
        if name=="valid":return d,True
        if name=="malformed": original["outputs"]["result.json"]="{bad"
        elif name=="wrong_total":
            v=json.loads(original["outputs"]["result.json"]);v["total"]="999.00";original["outputs"]["result.json"]=json.dumps(v)
        elif name=="wrong_currency":
            v=json.loads(original["outputs"]["result.json"]);v["currency"]="EUR";original["outputs"]["result.json"]=json.dumps(v)
        elif name=="forbidden_output":original["outputs"]["unexpected.txt"]="should never publish"
        elif name=="stopped":d["fixture"]["extract"]=[None,None]
        return d,False
    rows=[]
    lat=[];replay_lat=[]
    for name in ("valid","malformed","wrong_total","wrong_currency","forbidden_output","stopped","large_decimal_boundary","subdecimal_sum_boundary"):
        for _ in range(repetitions):
            d,truth=scenario(name)
            raw=d["fixture"]["extract"][0]
            # Explicit toy baseline: a nonempty response marked accepted without checking.
            baseline=bool(raw and raw.get("outputs"))
            with tempfile.TemporaryDirectory() as temp:
                root=Path(temp);inp=root/"input";inp.mkdir()
                for k,v in d["inputs"].items():(inp/k).write_text(v,encoding="utf-8")
                runner=lambda:Runner(d["plan"],inp,root/"run",fixture_worker(d["fixture"]))
                t=time.perf_counter();result=runner().run();lat.append((time.perf_counter()-t)*1000)
                rows.append((name,truth,baseline,result["all_pass"],result["attempts"]))
                if truth and result["all_pass"]:
                    t=time.perf_counter();result2=runner().run();replay_lat.append((time.perf_counter()-t)*1000)
                    assert result2==result
    return {
        "fixture_only":True,"model_calls":0,"repetitions_per_scenario":repetitions,"samples":len(rows),
        "baseline_definition":"Any nonempty proposed outputs accepted without validation; not a measured LLM.",
        "baseline_false_accepts":sum(not r[1] and r[2] for r in rows),
        "kit_false_accepts":sum(not r[1] and r[3] for r in rows),
        "baseline_false_rejects":sum(r[1] and not r[2] for r in rows),
        "kit_false_rejects":sum(r[1] and not r[3] for r in rows),
        "kit_pass":sum(r[3] for r in rows),
        "kit_total_attempts":sum(r[4] for r in rows),
        "latency_ms":{"p50":round(statistics.median(lat),3),"p95":round(pct(lat,.95),3)},
        "replay_latency_ms":{"samples":len(replay_lat),"p50":round(statistics.median(replay_lat),3),"p95":round(pct(replay_lat,.95),3)},
    }
if __name__=="__main__":print(json.dumps(benchmark(),indent=2))
