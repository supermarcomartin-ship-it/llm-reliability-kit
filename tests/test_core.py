import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from reliability_kit.core import Runner, RunLock, Fault, ContractError, TransientWorkerError, canonical, hash_bytes, strict_json, validate_plan
from reliability_kit.demos import demo

def task(id="one", deps=(), **kw):
    return {"id":id,"instructions":"produce exact output","outputs":{"out.json":{"format":"json","schema":{"type":"object","properties":{"ok":{"type":"boolean"}},"required":["ok"]}}},"depends_on":list(deps),**kw}
def response(value=True, **kw):
    return {"outputs":{"out.json":json.dumps({"ok":value})},**kw}

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.base=Path(self.tmp.name)
        self.input=self.base/"inputs"; self.input.mkdir()
        self.run_dir=self.base/"run"
    def tearDown(self): self.tmp.cleanup()
    def run_plan(self, tasks, worker, **opts):
        plan={"version":1,"tasks":tasks,**opts.pop("plan",{})}
        return Runner(plan,self.input,self.run_dir,worker,**opts).run()
    def test_early_stop_retry_dependency_and_replay(self):
        calls=[]
        def work(ctx):
            calls.append((ctx["task_id"],ctx["attempt"]))
            if ctx["task_id"]=="one" and ctx["attempt"]==1:return None
            if ctx["task_id"]=="two":
                self.assertIn("one",ctx["dependencies"])
                self.assertEqual(ctx["dependencies"]["one"]["outputs"]["out.json"],json.dumps({"ok":True}))
            return response()
        tasks=[task("two",["one"]),task("one")]
        result=self.run_plan(tasks,work)
        self.assertTrue(result["all_pass"])
        self.assertEqual(calls,[("one",1),("one",2),("two",1)])
        first=(self.run_dir/"artifacts"/"one"/"out.json").read_bytes()
        calls.clear()
        result=self.run_plan(tasks,work)
        self.assertTrue(result["all_pass"]);self.assertEqual(calls,[])
        self.assertEqual(first,(self.run_dir/"artifacts"/"one"/"out.json").read_bytes())
    def test_permission_gate_skips_only_dependents(self):
        seen=[]
        def work(c):
            seen.append(c["task_id"])
            return {"blocked":"owner_permission_required"} if c["task_id"]=="gate" else response()
        r=self.run_plan([task("gate"),task("dep",["gate"]),task("independent"),task("grand",["dep"])],work)
        self.assertEqual(seen,["gate","independent"])
        self.assertEqual(r["tasks"]["gate"]["status"],"BLOCKED")
        self.assertEqual(r["tasks"]["dep"]["status"],"SKIPPED_DEP")
        self.assertEqual(r["tasks"]["grand"]["status"],"SKIPPED_DEP")
        self.assertEqual(r["tasks"]["independent"]["status"],"PASS")
    def test_same_failure_twice_circuit_breaker(self):
        r=self.run_plan([task()],lambda c:None)
        self.assertEqual(r["attempts"],2)
        self.assertIn("repeated_failure_circuit_breaker",r["tasks"]["one"]["reason"])
    def test_transient_retry_distinct_then_pass(self):
        def w(c):
            if c["attempt"]==1:raise TransientWorkerError
            if c["attempt"]==2:return {}
            return response()
        r=self.run_plan([task()],w)
        self.assertTrue(r["all_pass"]); self.assertEqual(r["attempts"],3)
    def test_forbidden_output_has_no_effects(self):
        def w(c):return {"outputs":{"../../escape":"not allowed","out.json":"{\"ok\":true}"}}
        r=self.run_plan([task()],w)
        self.assertEqual(r["tasks"]["one"]["reason"],"undeclared_output_refused")
        self.assertFalse((self.base/"escape").exists())
        self.assertFalse((self.run_dir/"artifacts"/"one").exists())
    def test_unapproved_action_never_published(self):
        r=self.run_plan([task()],lambda c:response(actions=["shell"]))
        self.assertEqual(r["tasks"]["one"]["reason"],"unapproved_action_refused")
        self.assertFalse((self.run_dir/"artifacts"/"one").exists())
    def test_builtin_action_default_off(self):
        t=task(allowed_actions=["safe"])
        r=self.run_plan([t],lambda c:response(actions=["safe"]),plan={"actions":{"safe":{"kind":"verify_outputs"}}})
        self.assertEqual(r["tasks"]["one"]["reason"],"commands_disabled")
    def test_builtin_action_explicit_opt_in(self):
        t=task(allowed_actions=["safe"])
        r=self.run_plan([t],lambda c:response(actions=["safe"]),plan={"actions":{"safe":{"kind":"verify_outputs"}}},enable_commands=True)
        self.assertTrue(r["all_pass"])
    def test_no_arbitrary_action_in_contract(self):
        with self.assertRaises(ContractError):
            validate_plan({"version":1,"tasks":[task()],"actions":{"root":{"kind":"shell"}}})
    def test_wrong_schema_blocks(self):
        r=self.run_plan([task()],lambda c:response("true"))
        self.assertEqual(r["tasks"]["one"]["reason"],"output_schema_mismatch")
    def test_extra_schema_field_blocks(self):
        r=self.run_plan([task()],lambda c:{"outputs":{"out.json":'{"ok":true,"extra":1}'}})
        self.assertEqual(r["tasks"]["one"]["reason"],"output_schema_mismatch")
    def test_duplicate_key_json_blocks(self):
        r=self.run_plan([task()],lambda c:{"outputs":{"out.json":'{"ok":true,"ok":false}'}})
        self.assertEqual(r["tasks"]["one"]["status"],"BLOCKED")
    def test_nonfinite_json_blocks(self):
        with self.assertRaises(ContractError): strict_json("1e999")
        with self.assertRaises(ContractError): strict_json("NaN")
    def test_missing_or_changed_input_preflight_no_call(self):
        (self.input/"pin.txt").write_text("wrong")
        calls=[]
        r=self.run_plan([task(inputs={"pin.txt":hash_bytes(b"expected")})],lambda c:calls.append(c))
        self.assertEqual(calls,[]); self.assertEqual(r["tasks"]["one"]["reason"],"input_hash_mismatch")
    def test_input_tamper_invalidates_cached_dependents(self):
        pin=self.input/"pin.txt";pin.write_bytes(b"approved")
        tasks=[task("a",inputs={"pin.txt":hash_bytes(b"approved")}),task("b",["a"])]
        r=self.run_plan(tasks,lambda c:response())
        self.assertTrue(r["all_pass"])
        pin.write_bytes(b"changed")
        calls=[]
        r=self.run_plan(tasks,lambda c:calls.append(c))
        self.assertEqual(calls,[]);self.assertEqual(r["tasks"]["a"]["status"],"BLOCKED");self.assertEqual(r["tasks"]["b"]["reason"],"dependency_integrity_invalidated")
    def test_receipt_tamper_invalidates(self):
        self.run_plan([task()],lambda c:response())
        (self.run_dir/"artifacts"/"one"/"out.json").write_text('{"ok":false}')
        r=self.run_plan([task()],lambda c:self.fail("must not rerun"))
        self.assertEqual(r["tasks"]["one"]["status"],"BLOCKED")
    def test_symlink_artifact_blocks_one_task_only(self):
        self.run_plan([task("a"),task("b")],lambda c:response())
        original=self.run_dir/"artifacts"/"a"
        moved=self.base/"displaced-a";original.rename(moved)
        try:original.symlink_to(moved,target_is_directory=True)
        except OSError:self.skipTest("symlink unsupported")
        r=self.run_plan([task("a"),task("b")],lambda c:self.fail("must not rerun"))
        self.assertEqual(r["tasks"]["a"]["status"],"BLOCKED")
        self.assertEqual(r["tasks"]["b"]["status"],"PASS")
    def test_changed_contract_refused(self):
        self.run_plan([task()],lambda c:response())
        with self.assertRaisesRegex(Fault,"contract_or_execution_policy_changed"):
            self.run_plan([task(instructions="different")],lambda c:self.fail("must not call"))
    def test_changed_adapter_refused(self):
        self.run_plan([task()],lambda c:response(),worker_identity="v1")
        with self.assertRaisesRegex(Fault,"contract_or_execution_policy_changed"):
            self.run_plan([task()],lambda c:self.fail("must not call"),worker_identity="v2")
    def test_symlink_input_refused(self):
        outer=self.base/"other.txt";outer.write_bytes(b"outside")
        try:(self.input/"input.txt").symlink_to(outer)
        except OSError:self.skipTest("symlink unsupported")
        r=self.run_plan([task(inputs={"input.txt":hash_bytes(b"outside")})],lambda c:self.fail("unexpected dispatch"))
        self.assertEqual(r["tasks"]["one"]["reason"],"symlink_refused")
    def test_crash_before_publish_resumes_only_incomplete(self):
        plan={"version":1,"tasks":[task("a"),task("b",["a"])]}
        runner=Runner(plan,self.input,self.run_dir,lambda c:response())
        with RunLock(self.run_dir/"run.lock.sqlite"):
            runner.load();runner.deadline=10**20
            runner.run_task("a")
            state=runner.state["tasks"]["b"];state["attempt"]=1;runner.event("b","RUNNING","dispatch")
        calls=[]
        result=Runner(plan,self.input,self.run_dir,lambda c:(calls.append(c["task_id"]),response())[1]).run()
        self.assertEqual(calls,["b"]);self.assertTrue(result["all_pass"])
    def test_crash_after_atomic_publish_recovers_receipt(self):
        plan={"version":1,"tasks":[task()]}
        runner=Runner(plan,self.input,self.run_dir,lambda c:response())
        with RunLock(self.run_dir/"run.lock.sqlite"):
            runner.load();runner.state["tasks"]["one"]["attempt"]=1
            runner.event("one","RUNNING","dispatch")
            runner.publish("one",{"out.json":json.dumps({"ok":True}).encode()},[])
        r=Runner(plan,self.input,self.run_dir,lambda c:self.fail("must not call")).run()
        self.assertTrue(r["all_pass"]); self.assertEqual(r["tasks"]["one"]["reason"],"recovered_committed_artifact")
    def test_interrupted_effect_never_replayed(self):
        plan={"version":1,"tasks":[task()]}
        runner=Runner(plan,self.input,self.run_dir,lambda c:response())
        with RunLock(self.run_dir/"run.lock.sqlite"):
            runner.load(); runner.state["tasks"]["one"]["attempt"]=1
            runner.event("one","RUNNING","dispatch",effect_started=True)
        r=Runner(plan,self.input,self.run_dir,lambda c:self.fail("must not call")).run()
        self.assertEqual(r["tasks"]["one"]["reason"],"interrupted_action_reconcile_manually")
    def test_concurrent_run_lock(self):
        with RunLock(self.base/"lock.sqlite"):
            with self.assertRaisesRegex(Fault,"run_already_locked"):
                with RunLock(self.base/"lock.sqlite"):pass
    def test_cycle_and_path_collisions_rejected(self):
        with self.assertRaisesRegex(ContractError,"dependency_cycle"):
            validate_plan({"version":1,"tasks":[task("a",["b"]),task("b",["a"])]})
        with self.assertRaises(ContractError):
            validate_plan({"version":1,"tasks":[task(outputs={"a.json":{"format":"json"},"A.json":{"format":"json"}})]})
    def test_ground_truth_wrong_amount_rejected(self):
        d=demo("invoice")
        for name,raw in d["inputs"].items():(self.input/name).write_bytes(raw.encode("utf-8"))
        bad=copy.deepcopy(d["fixture"]["extract"][0]); value=json.loads(bad["outputs"]["result.json"]);value["total"]="999.00";bad["outputs"]["result.json"]=json.dumps(value)
        r=Runner(d["plan"],self.input,self.run_dir,lambda c:bad).run()
        self.assertEqual(r["tasks"]["extract"]["reason"],"source_ground_truth_mismatch")
    def test_operator_requeue_preserves_pass_and_unskips_only_dependents(self):
        tasks=[task("gate"),task("dep",["gate"]),task("independent"),task("other_gate"),task("other_dep",["gate","other_gate"])]
        plan={"version":1,"tasks":tasks}
        calls=[]
        def w(c):
            calls.append(c["task_id"])
            if c["task_id"]=="other_gate" or (c["task_id"]=="gate" and c["attempt"]==1):
                return {"blocked":"owner_permission_required"}
            return response()
        result=Runner(plan,self.input,self.run_dir,w).run()
        self.assertEqual(result["tasks"]["independent"]["status"],"PASS")
        initial=(self.run_dir/"artifacts"/"independent"/"_receipt.json").read_bytes()
        calls.clear()
        result=Runner(plan,self.input,self.run_dir,w).run(requeue_blocked="gate")
        self.assertEqual(calls,["gate","dep"])
        self.assertEqual(result["tasks"]["other_dep"]["status"],"SKIPPED_DEP")
        self.assertEqual(result["tasks"]["dep"]["status"],"PASS")
        self.assertEqual(initial,(self.run_dir/"artifacts"/"independent"/"_receipt.json").read_bytes())
    def test_operator_requeue_cannot_override_hard_validation_failure(self):
        plan={"version":1,"tasks":[task()]}
        Runner(plan,self.input,self.run_dir,lambda c:response("wrong")).run()
        with self.assertRaisesRegex(Fault,"requeue_not_eligible"):
            Runner(plan,self.input,self.run_dir,lambda c:self.fail("must not call")).run(requeue_blocked="one")
    def test_adapter_mutation_does_not_change_trusted_schema(self):
        def w(ctx):
            ctx["expected_outputs"]["out.json"].pop("schema")
            return response("wrong")
        r=self.run_plan([task()],w)
        self.assertEqual(r["tasks"]["one"]["reason"],"output_schema_mismatch")
    def test_cli_real_demo_and_idempotency(self):
        root=Path(__file__).resolve().parents[1]
        ex=root/"examples"/"queue"
        cmd=[sys.executable,"-B","-m","reliability_kit","run",str(ex/"plan.json"),"--input-root",str(ex/"inputs"),"--run-dir",str(self.run_dir),"--fixture",str(ex/"fixture.json")]
        first=subprocess.run(cmd,cwd=root,text=True,capture_output=True)
        self.assertEqual(first.returncode,2,first.stderr);r=json.loads(first.stdout)
        self.assertEqual(r["state_counts"],{"PASS":3,"BLOCKED":1,"SKIPPED_DEP":1,"PENDING":0,"RUNNING":0})
        self.assertEqual(r["attempts"],5); self.assertFalse((self.run_dir/"artifacts"/"dependent-install").exists())
        before=(self.run_dir/"state.json").read_bytes()
        second=subprocess.run(cmd,cwd=root,text=True,capture_output=True)
        self.assertEqual(second.returncode,2);self.assertEqual(before,(self.run_dir/"state.json").read_bytes())

if __name__=="__main__": unittest.main()
