"""Synthetic, deterministic fixtures; never real LLM calls or outside actions."""
import json
from .core import hash_bytes, validate_plan

def pretty(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"

def text_output():
    return {"format": "text"}

def json_output(properties):
    return {"format": "json", "schema": {"type": "object", "properties": {k: {"type": v} for k, v in properties.items()}, "required": list(properties), "additionalProperties": False}}

def demo(name):
    if name == "invoice":
        input_files = {"invoice.json": pretty({"id": "DEMO-001", "currency": "USD", "date": "2026-12-01", "items": [{"line_total": "10.25"}, {"line_total": "5.25"}]})}
        expected = {"id": "DEMO-001", "currency": "USD", "date": "2026-12-01", "total": "15.50"}
        spec = json_output({"id": "string", "currency": "string", "date": "string", "total": "string"})
        rules = [{"kind": "equals_input", "input": "invoice.json", "input_pointer": "/" + k, "output": "result.json", "output_pointer": "/" + k} for k in ("id", "currency", "date")]
        rules.append({"kind":"sum_input_items","input":"invoice.json","input_pointer":"/items","item_pointer":"/line_total","output":"result.json","output_pointer":"/total"})
        tasks = [{"id":"extract","instructions":"Extract only fields from synthetic invoice. Decimal totals must equal source.","inputs":{"invoice.json": hash_bytes(input_files["invoice.json"].encode())},"outputs":{"result.json":spec},"rules":rules}]
        fixtures = {"extract":[{"outputs":{"result.json":pretty(expected)}}]}
    elif name == "report":
        input_files = {"metrics.json": pretty({"period":"Q3 2026", "regions":[{"count":7},{"count":5},{"count":9}]})}
        expected = {"period":"Q3 2026","total":21}
        markdown = "# Demonstration report\n\nQ3 2026: **21** records.\n\nSource: metrics.json (synthetic).\n"
        tasks = [{"id":"calculate","instructions":"Verify total against synthetic data.","inputs":{"metrics.json":hash_bytes(input_files["metrics.json"].encode())},"outputs":{"metrics-output.json":json_output({"period":"string","total":"integer"})},"rules":[{"kind":"equals_input","input":"metrics.json","input_pointer":"/period","output":"metrics-output.json","output_pointer":"/period"},{"kind":"sum_input_items","input":"metrics.json","input_pointer":"/regions","item_pointer":"/count","output":"metrics-output.json","output_pointer":"/total"}]},
                 {"id":"render","instructions":"Render the verified data into a report without new claims.","depends_on":["calculate"],"outputs":{"report.md":{"format":"text","sha256":hash_bytes(markdown.encode())}}}]
        fixtures = {"calculate":[{"outputs":{"metrics-output.json":pretty(expected)}}],"render":[{"outputs":{"report.md":markdown}}]}
    elif name == "queue":
        input_files = {"rows.csv": "id,category\n1,alpha\n2,beta\n3,alpha\n"}
        clean = pretty({"rows":[{"id":1,"category":"alpha"},{"id":2,"category":"beta"},{"id":3,"category":"alpha"}]})
        classified = pretty({"alpha":2,"beta":1})
        markdown = "id,count\nalpha,2\nbeta,1\n"
        tasks = [
            {"id":"owner-gate","instructions":"Requires new owner approval; do not invent it.","outputs":{"receipt.json":json_output({"approved":"boolean"})}},
            {"id":"dependent-install","instructions":"Only after authentic gate is PASS; demo must not call this.","depends_on":["owner-gate"],"outputs":{"install.json":json_output({"installed":"boolean"})}},
            {"id":"clean","instructions":"Clean the declared synthetic CSV.","inputs":{"rows.csv":hash_bytes(input_files["rows.csv"].encode())},"outputs":{"clean.json":{"format":"json","sha256":hash_bytes(clean.encode())}}},
            {"id":"classify","instructions":"Classify verified clean rows. Retry once only on incomplete output.","depends_on":["clean"],"max_attempts":2,"outputs":{"classify.json":{"format":"json","sha256":hash_bytes(classified.encode())}}},
            {"id":"export","instructions":"Export verified classification as CSV.","depends_on":["classify"],"outputs":{"summary.csv":{"format":"text","sha256":hash_bytes(markdown.encode())}}},
        ]
        fixtures = {"owner-gate":[{"blocked":"owner_permission_required"},{"outputs":{"receipt.json":"{\"approved\":true}"}}],"dependent-install":[{"outputs":{"install.json":"{\"installed\":true}"}}],"clean":[{"outputs":{"clean.json":clean}}],"classify":[None,{"outputs":{"classify.json":classified}}],"export":[{"outputs":{"summary.csv":markdown}}]}
    else:
        raise ValueError("unknown_demo")
    plan = {"version":1,"route":{"provider":"offline-fixture","model":"synthetic","configuration_id":"demo-v1"},"max_attempts":3,"max_run_seconds":300,"tasks":tasks}
    validate_plan(plan)
    return {"plan":plan,"fixture":fixtures,"inputs":input_files}
