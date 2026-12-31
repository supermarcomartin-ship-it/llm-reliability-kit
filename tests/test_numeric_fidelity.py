"""Regression for exact numeric integrity: worker outputs are untrusted."""
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest
from reliability_kit.core import Runner, ContractError, Fault, strict_json, canonical, hash_bytes, schema_valid, VERSION

class NumericFidelityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.inp=self.root/"input"; self.inp.mkdir()
        self.run_dir=self.root/"run"
    def tearDown(self):self.tmp.cleanup()
    def plan(self, source, kind="equals_input"):
        raw=source.encode("utf-8")
        (self.inp/"source.json").write_bytes(raw)
        rule={"kind":kind,"input":"source.json","input_pointer":"/amount" if kind=="equals_input" else "/items","output":"out.json","output_pointer":"/amount"}
        if kind=="sum_input_items":rule["item_pointer"]="/value"
        return {"version":1,"tasks":[{"id":"verify","instructions":"Exact amount","inputs":{"source.json":hash_bytes(raw)},"outputs":{"out.json":{"format":"json","schema":{"type":"object","properties":{"amount":{"type":"number"}},"required":["amount"]}}},"rules":[rule]}]}
    def verify(self,source,proposal,kind="equals_input"):
        plan=self.plan(source,kind)
        return Runner(plan,self.inp,self.run_dir,lambda ctx:{"outputs":{"out.json":proposal}}).run()
    def test_large_decimal_false_pass(self):
        result=self.verify('{"amount":9007199254740993.0}','{"amount":9007199254740992.0}')
        self.assertFalse(result["all_pass"])
        self.assertEqual(result["tasks"]["verify"]["reason"],"source_ground_truth_mismatch")
        self.assertFalse((self.run_dir/"artifacts"/"verify").exists())
    def test_sum_precision_false_pass(self):
        result=self.verify('{"items":[{"value":0.10000000000000001}]}','{"amount":0.1}',"sum_input_items")
        self.assertFalse(result["all_pass"])
        self.assertEqual(result["tasks"]["verify"]["reason"],"source_ground_truth_mismatch")
    def test_lossless_sum_valid(self):
        result=self.verify('{"items":[{"value":0.10000000000000001},{"value":0.2}]}','{"amount":0.30000000000000001}',"sum_input_items")
        self.assertTrue(result["all_pass"])
    def test_integer_decimal_equal(self):
        self.assertTrue(self.verify('{"amount":9007199254740993}','{"amount":9007199254740993.0}')["all_pass"])
    def test_decimal_canonical_roundtrip(self):
        data=strict_json('{"x":[9007199254740993.0,0.10000000000000001,0.3,1e2,-0.0]}')
        self.assertEqual(canonical(data),b'{"x":[9007199254740993,0.10000000000000001,0.3,100,0]}')
        self.assertEqual(canonical(strict_json(canonical(data))),canonical(data))
        self.assertEqual(canonical(strict_json("1e308")),b"1"+b"0"*308)
        self.assertNotEqual(canonical(strict_json("9007199254740993.0")),canonical(strict_json("9007199254740992.0")))
    def test_decimal_overflow_underflow_nonfinite_refused(self):
        for raw in ("1e999","1e-999","1e309","NaN","Infinity"):
            with self.subTest(raw=raw),self.assertRaises(ContractError):strict_json(raw)
    def test_small_decimal_sum(self):
        self.assertTrue(self.verify('{"items":[{"value":0.1},{"value":0.2}]}','{"amount":0.3}',"sum_input_items")["all_pass"])
    def test_schema_numeric_enum_exact(self):
        rule={"type":"number","enum":[strict_json("9007199254740993.0")]}
        self.assertTrue(schema_valid(strict_json("9007199254740993"),rule))
        self.assertFalse(schema_valid(strict_json("9007199254740992.0"),rule))
        self.assertTrue(schema_valid(strict_json("1.0"),{"type":"integer"}))
        self.assertFalse(schema_valid(True,{"type":"number"}))
    def test_replay_exact_numeric_plan_without_call(self):
        plan=self.plan('{"amount":9007199254740993.0}')
        plan["tasks"][0]["outputs"]["out.json"]["schema"]["properties"]["amount"]["enum"]=[strict_json("9007199254740993.00")]
        result=Runner(plan,self.inp,self.run_dir,lambda _:{"outputs":{"out.json":'{"amount":9007199254740993.0}'}}).run()
        self.assertTrue(result["all_pass"])
        previous=(self.run_dir/"state.json").read_bytes()
        def forbidden(_):self.fail("replayed worker invocation")
        replay=Runner(plan,self.inp,self.run_dir,forbidden).run()
        self.assertEqual(result,replay)
        self.assertEqual(previous,(self.run_dir/"state.json").read_bytes())
    def test_legacy_checkpoint_refused(self):
        plan=self.plan('{"amount":1}')
        Runner(plan,self.inp,self.run_dir,lambda _:{"outputs":{"out.json":'{"amount":1}'}}).run()
        state=json.loads((self.run_dir/"state.json").read_bytes())
        state.pop("verifier_version",None)
        (self.run_dir/"state.json").write_text(json.dumps(state))
        with self.assertRaisesRegex(Fault,"verifier_version_changed"):
            Runner(plan,self.inp,self.run_dir,lambda _:self.fail("legacy PASS cannot be reused")).run()
    def test_binary_float_api_refused(self):
        with self.assertRaises(ContractError):canonical(0.1)

if __name__=="__main__":unittest.main()
