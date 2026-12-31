"""Loopback-only offline GUI over the exact same Runner core as the CLI."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import uuid
import webbrowser

from .core import (Runner, Fault, ContractError, absolute_path, canonical, checked_path,
                   fixture_worker, hash_bytes, obj, read_bounded, strict_json, validate_paths,
                   validate_plan, valid_rel, write_file)
from .demos import demo

MAX_BODY = 4 * 1024 * 1024
RUN_ID = re.compile(r"[a-f0-9]{32}\Z")

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LLM Reliability Kit</title>
<style>
:root{color-scheme:light;--ink:#192b3b;--muted:#586a7c;--blue:#1d546d;--line:#dbe5e9;--bg:#f3f7f8}
*{box-sizing:border-box} body{margin:0;background:var(--bg);color:var(--ink);font:15px system-ui,-apple-system,sans-serif}
header{background:#122b3b;color:white;padding:32px max(22px,calc((100vw - 1150px)/2));} h1{font-size:32px;margin:0 0 6px;letter-spacing:-.04em}
header p{margin:0;color:#c7dce6;max-width:760px;line-height:1.5} main{max-width:1150px;margin:24px auto;padding:0 20px}
.banner{background:#e6f0f4;border:1px solid #c0d6df;padding:14px 17px;border-radius:12px;margin-bottom:20px;line-height:1.45}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}.card{background:white;border:1px solid var(--line);border-radius:14px;padding:18px;box-shadow:0 3px 10px #25475908}
h2{font-size:20px;margin:0 0 12px} label{font-weight:650;display:block;margin:12px 0 5px}
small,.muted{color:var(--muted);line-height:1.4}
select,textarea{width:100%;border:1px solid #b9cbd2;border-radius:8px;padding:10px;color:var(--ink);background:#fff;font:inherit}
textarea{min-height:140px;font:12px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;resize:vertical}
button{border:1px solid var(--blue);border-radius:8px;padding:10px 15px;background:var(--blue);font-weight:650;color:white;cursor:pointer}
button.secondary{background:white;color:var(--blue)}button:disabled{opacity:.45;cursor:default}button:focus-visible,select:focus-visible,textarea:focus-visible{outline:3px solid #71b6cf}
.row{display:flex;gap:9px;flex-wrap:wrap;margin:14px 0}.stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.stat{padding:12px;background:#f6f9fa;border:1px solid #dfe8eb;border-radius:9px}.stat strong{display:block;font-size:23px;line-height:1.1}
table{border-collapse:collapse;width:100%;font-size:13px;margin-top:15px}th,td{padding:9px 5px;text-align:left;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
.tag{font-size:11px;padding:4px 6px;border-radius:5px;display:inline-block;font-weight:650;background:#e7eef0}.PASS{background:#d9efe3;color:#176640}.BLOCKED{background:#fae4d8;color:#8d3b16}.SKIPPED_DEP{background:#f9edc9;color:#755508}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f6f9fa;padding:12px;border:1px solid var(--line);border-radius:8px;font:12px/1.5 ui-monospace,monospace;max-height:300px;overflow:auto}
output{display:block;margin-top:10px;min-height:23px;color:#183f53}details{margin-top:14px}summary{cursor:pointer;color:var(--blue);font-weight:650}
@media(max-width:820px){.grid{grid-template-columns:1fr}header{padding:28px 20px}}
</style></head><body>
<header><h1>LLM Reliability Kit</h1><p>Define once. Run reliably. Verify every result. <strong>Offline preview · v0.1.1 candidate</strong></p></header>
<main><div class="banner"><strong>Local-only, no API key, no network provider.</strong> Use synthetic data or your own approved text. A blocked task never authorizes a privileged action; independent tasks keep going.</div>
<div class="grid"><section class="card"><h2>1 · Task contract</h2>
<label for="preset">Choose a template</label><select id="preset"><option value="queue">Repeatable workflow + blocked permission gate</option><option value="invoice">Invoice → structured data</option><option value="report">Evidence-based report</option></select>
<p class="muted" id="templateHint">Preview the contract and fixtures before running.</p>
<div class="row"><button id="load" class="secondary">Load template</button></div>
<label for="plan">Contract (JSON)</label><textarea id="plan" spellcheck="false"></textarea>
<details><summary>Inputs and mock worker proposals</summary><label for="inputs">Input file names → text</label><textarea id="inputs" spellcheck="false"></textarea><label for="fixture">Offline mock proposals (JSON)</label><textarea id="fixture" spellcheck="false"></textarea><small>Each task has a list of proposed responses by attempt. Null simulates an early stop.</small></details>
<div class="row"><button id="run">Run offline</button><button id="resume" class="secondary" disabled>Resume / verify exact replay</button><button id="download" class="secondary" disabled>Export accepted files</button></div>
<output id="message" role="status" aria-live="polite">Select a template to start.</output>
</section><section class="card"><h2>2 · Verified result</h2><div id="stats" class="stats"></div><table><thead><tr><th>Task</th><th>State</th><th>Attempts</th><th>Evidence / reason</th></tr></thead><tbody id="results"></tbody></table><h3>Accepted artifacts</h3><pre id="artifacts">Only PASS artifacts appear here.</pre><small id="receiptInfo"></small></section></div></main>
<script nonce="__NONCE__">
const token="__TOKEN__";const $=id=>document.getElementById(id);let runId=null,exportData=null;
const message=text=>{$("message").textContent=text};
async function post(path,payload){const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json","X-LLRK-Token":token},body:JSON.stringify(payload)});const v=await r.json();if(!r.ok)throw new Error(v.error||"Request failed");return v}
function busy(active){for(const id of ["run","load","preset"])$(id).disabled=active;$("resume").disabled=active||!runId;$("download").disabled=active||!exportData}
async function load(){busy(true);try{const d=await post("/api/demo",{name:$("preset").value});for(const k of ["plan","inputs","fixture"])$(k).value=JSON.stringify(d[k],null,2);message("Template loaded. Ready for offline execution.");runId=null;exportData=null}catch(e){message(e.message)}finally{busy(false)}}
function display(v){runId=v.run_id;exportData=v.artifacts;const s=v.summary;const labels=[["PASS",s.state_counts.PASS],["BLOCKED",s.state_counts.BLOCKED],["SKIPPED",s.state_counts.SKIPPED_DEP],["ATTEMPTS",s.attempts]];$("stats").replaceChildren();for(const [label,value] of labels){const d=document.createElement("div");d.className="stat";const b=document.createElement("strong");b.textContent=value;d.append(b,document.createTextNode(label));$("stats").append(d)}$("results").replaceChildren();for(const [name,r] of Object.entries(s.tasks)){const tr=document.createElement("tr");for(const val of [name,r.status,r.attempt,r.reason||""]){const td=document.createElement("td");td.textContent=val;if(val===r.status){td.textContent="";const tag=document.createElement("span");tag.className="tag "+r.status;tag.textContent=r.status;td.append(tag)}tr.append(td)}$("results").append(tr)}$("artifacts").textContent=JSON.stringify(v.artifacts,null,2);$("receiptInfo").textContent="Contract SHA-256: "+s.contract_sha256+" · Run "+runId;message(s.all_pass?"PASS — all declared tasks verified.":"Complete with HOLD — blocked dependencies skipped; independent eligible work continued.")}
async function execute(resume){busy(true);message("Running / verifying…");try{const payload=resume?{run_id:runId}:{raw_plan:$("plan").value,raw_inputs:$("inputs").value,raw_fixture:$("fixture").value};display(await post(resume?"/api/resume":"/api/run",payload))}catch(e){message(e.message)}finally{busy(false)}}
$("load").addEventListener("click",load);$("preset").addEventListener("change",load);$("run").addEventListener("click",()=>execute(false));$("resume").addEventListener("click",()=>execute(true));$("download").addEventListener("click",()=>{const blob=new Blob([JSON.stringify(exportData,null,2)],{type:"application/json"});const a=document.createElement("a");const url=URL.createObjectURL(blob);a.href=url;a.download="accepted-artifacts.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)});load();
</script></body></html>"""


class WorkStore:
    def __init__(self, root: Path):
        self.root = absolute_path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def create(self, payload):
        # Browser keeps JSON editor text raw, not JS binary-number parsed.
        if type(payload) is dict and set(payload) == {"raw_plan", "raw_inputs", "raw_fixture"}:
            if not all(type(v) is str for v in payload.values()):
                raise ContractError("invalid_raw_json_editors")
            payload = {key: strict_json(payload["raw_"+key]) for key in ("plan", "inputs", "fixture")}
        obj(payload, {"plan", "fixture", "inputs"}, {"plan", "fixture", "inputs"})
        validate_plan(payload["plan"])
        if len(payload["plan"]["tasks"]) > 64:
            raise ContractError("gui_task_limit")
        fixture_worker(payload["fixture"])
        inputs = payload["inputs"]
        if (type(inputs) is not dict or len(inputs) > 128 or not all(valid_rel(k) and type(v) is str for k,v in inputs.items())):
            raise ContractError("invalid_input_files")
        validate_paths(inputs)
        if len(canonical(payload)) > MAX_BODY:
            raise ContractError("gui_request_size_limit")
        run_id = uuid.uuid4().hex
        root = checked_path(self.root,run_id)
        root.mkdir()
        inp = root/"input"; inp.mkdir()
        for rel,text in inputs.items():
            write_file(checked_path(inp,rel),text.encode("utf-8"))
        write_file(root/"bundle.json",canonical(payload))
        return self.resume(run_id)

    def resume(self, run_id):
        if type(run_id) is not str or not RUN_ID.fullmatch(run_id):
            raise ContractError("invalid_run_id")
        root = checked_path(self.root,run_id)
        if not root.is_dir():
            raise ContractError("run_not_found")
        payload = strict_json(read_bounded(root/"bundle.json",MAX_BODY))
        fixture = payload["fixture"]
        worker_identity = "gui-fixture:" + hash_bytes(canonical(fixture))
        runner=Runner(payload["plan"],root/"input",root/"run",fixture_worker(fixture),False,worker_identity)
        result=runner.run()
        out={}
        for tid,rec in result["tasks"].items():
            if rec["status"]=="PASS":
                receipt,files=runner.verify_receipt(tid,rec["receipt_sha256"])
                out[tid]={"receipt_sha256":receipt,"files":files}
        return {"run_id":run_id,"summary":result,"artifacts":out}


class Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.0"
    def setup(self):
        super().setup()
        self.connection.settimeout(15)
    def log_message(self, *args):
        pass # no request bodies, tokens, or source text in server log
    def response(self,status,body,content_type="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy",f"default-src 'none'; script-src 'nonce-{self.server.nonce}'; style-src 'unsafe-inline'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)
    def send_json(self,status,value):
        self.response(status,canonical(value))
    def host_ok(self):
        # DNS rebinding and duplicate headers fail closed.
        return self.headers.get_all("Host")==[self.server.host_header]
    def do_GET(self):
        if not self.host_ok():
            return self.send_json(403,{"error":"host_refused"})
        if self.path!="/":
            return self.send_json(404,{"error":"not_found"})
        html=PAGE.replace("__NONCE__",self.server.nonce).replace("__TOKEN__",self.server.token)
        self.response(200,html.encode("utf-8"),"text/html; charset=utf-8")
    def do_POST(self):
        if (not self.host_ok() or self.headers.get_all("Origin") != [self.server.origin] or
                self.headers.get_all("X-LLRK-Token") != [self.server.token]):
            return self.send_json(403,{"error":"origin_or_token_refused"})
        if self.headers.get_all("Transfer-Encoding") or len(self.headers.get_all("Content-Length",[]))!=1:
            return self.send_json(400,{"error":"invalid_length"})
        try:
            length=int(self.headers.get("Content-Length",""))
            if not 0<length<=MAX_BODY:
                return self.send_json(413,{"error":"request_too_large"})
            if self.headers.get_content_type()!="application/json":
                return self.send_json(415,{"error":"json_required"})
            raw=self.rfile.read(length)
            if len(raw)!=length:raise ContractError("incomplete_request")
            value=strict_json(raw)
            if self.path=="/api/demo":
                obj(value,{"name"},{"name"})
                result=demo(value["name"])
            elif self.path=="/api/run":
                result=self.server.store.create(value)
            elif self.path=="/api/resume":
                obj(value,{"run_id"},{"run_id"})
                result=self.server.store.resume(value["run_id"])
            else:return self.send_json(404,{"error":"not_found"})
            self.send_json(200,result)
        except (ContractError,Fault,ValueError,KeyError,TypeError,OSError,RecursionError) as exc:
            self.send_json(400,{"error":exc.code if isinstance(exc,Fault) else str(exc) if isinstance(exc,ContractError) else "invalid_request_or_state"})
    def do_OPTIONS(self):
        self.send_json(403,{"error":"cross_origin_refused"})


def make_server(root: Path,port=0):
    server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    server.daemon_threads=True
    server.host_header=f"127.0.0.1:{server.server_address[1]}"
    server.origin="http://"+server.host_header
    server.token=secrets.token_urlsafe(32)
    server.nonce=secrets.token_urlsafe(24)
    server.store=WorkStore(root)
    return server

def main(argv=None):
    p=argparse.ArgumentParser(prog="llm-reliability-kit-gui")
    p.add_argument("--work-dir",required=True,type=Path,help="Explicit private run storage folder")
    p.add_argument("--port",type=int,default=0,help="Loopback port; 0 chooses automatically")
    p.add_argument("--no-open",action="store_true")
    args=p.parse_args(argv)
    with make_server(args.work_dir,args.port) as server:
        print(server.origin,flush=True)
        if not args.no_open:webbrowser.open(server.origin)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
    return 0
if __name__=="__main__":raise SystemExit(main())
