import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib import request,error
from reliability_kit.gui import make_server
from reliability_kit.demos import demo

class GuiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.server=make_server(Path(self.tmp.name))
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup()
    def post(self,path,data,csrf=True,origin=None,host=None):
        headers={"Content-Type":"application/json","Origin":origin or self.server.origin}
        if csrf:headers["X-LLRK-Token"]=self.server.token
        if host:headers["Host"]=host
        req=request.Request(self.server.origin+path,data=json.dumps(data).encode(),headers=headers)
        return request.urlopen(req,timeout=5)
    def test_gui_loopback_run_and_resume(self):
        with request.urlopen(self.server.origin,timeout=5) as r:
            html=r.read().decode();self.assertIn("Run offline",html);self.assertIn("nonce-",r.headers["Content-Security-Policy"])
        with self.post("/api/demo",{"name":"queue"}) as r:
            fixture=json.load(r)
        with self.post("/api/run",fixture) as r:
            out=json.load(r)
        self.assertEqual(out["summary"]["state_counts"]["PASS"],3)
        self.assertEqual(out["summary"]["tasks"]["owner-gate"]["status"],"BLOCKED")
        self.assertEqual(set(out["artifacts"]),{"clean","classify","export"})
        with self.post("/api/resume",{"run_id":out["run_id"]}) as r:
            replay=json.load(r)
        self.assertEqual(out,replay)
    def test_csrf_origin_host_and_path_refusal(self):
        for kw in ({"csrf":False},{"origin":"http://bad.example"},{"host":"bad.example"}):
            with self.assertRaises(error.HTTPError) as e:self.post("/api/run",demo("invoice"),**kw)
            self.assertEqual(e.exception.code,403)
        with self.assertRaises(error.HTTPError) as e:self.post("/api/resume",{"run_id":"../other"})
        self.assertEqual(e.exception.code,400)
        self.assertEqual(list(Path(self.tmp.name).iterdir()),[])
    def test_raw_editor_preserves_exact_numeric_enum(self):
        raw_plan='{"version":1,"tasks":[{"id":"check","instructions":"Exact value","outputs":{"out.json":{"format":"number","schema":{"type":"number","enum":[9007199254740993.0]}}}}]}'.replace('"format":"number"','"format":"json"')
        wrong={"raw_plan":raw_plan,"raw_inputs":"{}","raw_fixture":json.dumps({"check":[{"outputs":{"out.json":"9007199254740992.0"}}]})}
        with self.post("/api/run",wrong) as r: result=json.load(r)
        self.assertEqual(result["summary"]["tasks"]["check"]["reason"],"output_schema_mismatch")
        exact={**wrong,"raw_fixture":json.dumps({"check":[{"outputs":{"out.json":"9007199254740993.0"}}]})}
        with self.post("/api/run",exact) as r: result=json.load(r)
        self.assertTrue(result["summary"]["all_pass"])
    def test_untrusted_html_and_action_not_executed(self):
        d=demo("invoice")
        d["fixture"]["extract"][0]={"outputs":{"../outside":"escape","result.json":"<script>bad</script>"}}
        with self.post("/api/run",d) as r:out=json.load(r)
        self.assertEqual(out["summary"]["tasks"]["extract"]["reason"],"undeclared_output_refused")
        self.assertEqual(out["artifacts"],{})

if __name__=="__main__":unittest.main()
