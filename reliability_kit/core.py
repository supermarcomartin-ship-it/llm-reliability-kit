"""Deterministic, restartable task harness. Trusted plan and adapter; untrusted proposals."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone
from typing import Any, Callable

VERSION = "0.1.1"
STATES = {"PENDING", "RUNNING", "PASS", "BLOCKED", "SKIPPED_DEP"}
TERMINAL = {"PASS", "BLOCKED", "SKIPPED_DEP"}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}


class ContractError(ValueError):
    pass


class Fault(Exception):
    """Safe, bounded reason code; no provider or source contents in audit state."""
    def __init__(self, code: str, retry: bool = False):
        self.code = code
        self.retry = retry
        super().__init__(code)


class TransientWorkerError(Exception):
    """Adapter may raise this to request a bounded retry without recording secret details."""


Worker = Callable[[dict[str, Any]], dict[str, Any] | None]


def utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def reject_duplicate(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ContractError("duplicate_json_key")
        result[k] = v
    return result


def bounded_decimal(value: str | Decimal) -> Decimal:
    try:
        result = value if type(value) is Decimal else Decimal(value)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ContractError("invalid_json_number") from exc
    if not result.is_finite():
        raise ContractError("nonfinite_json")
    parts = result.as_tuple()
    # Bound coefficient/exponent before expanding to a canonical representation.
    if len(parts.digits) > 400 or abs(parts.exponent) > 308 or (result and abs(result.adjusted()) > 308):
        raise ContractError("json_number_range")
    return result


def bounded_int(value: str) -> int:
    if len(value.lstrip("-")) > 309:
        raise ContractError("json_number_range")
    return int(value)


def strict_json(data: str | bytes) -> Any:
    def bad_constant(_):
        raise ContractError("nonfinite_json")
    return json.loads(data, object_pairs_hook=reject_duplicate, parse_constant=bad_constant,
                      parse_int=bounded_int, parse_float=bounded_decimal)


def canonical(value: Any) -> bytes:
    """Lossless deterministic JSON. Numerically equal integer/decimal normalize alike.
    Binary floats from a Python caller are refused, never reinterpreted as exact source.
    """
    def encode(v, depth=0):
        if depth > 128:
            raise ContractError("canonical_depth_limit")
        if v is None:
            return "null"
        if v is True:
            return "true"
        if v is False:
            return "false"
        if type(v) is int:
            raw = str(v)
            bounded_int(raw)
            return raw
        if type(v) is Decimal:
            d = bounded_decimal(v)
            if not d:
                return "0"
            raw = format(d, "f")
            return raw.rstrip("0").rstrip(".") if "." in raw else raw
        if type(v) is float:
            raise ContractError("binary_float_refused_use_decimal")
        if type(v) is str:
            return json.dumps(v, ensure_ascii=False, allow_nan=False)
        if type(v) is list:
            return "[" + ",".join(encode(item, depth + 1) for item in v) + "]"
        if type(v) is dict and all(type(k) is str for k in v):
            return "{" + ",".join(encode(k, depth + 1) + ":" + encode(v[k], depth + 1) for k in sorted(v)) + "}"
        raise ContractError("unsupported_json_type")
    return encode(value).encode("utf-8")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractError(message)


def obj(value, fields, required=()):
    require(type(value) is dict and not set(value) - set(fields) and set(required) <= set(value), "invalid_object_fields")


def integer(value, lo, hi, name):
    require(type(value) is int and lo <= value <= hi, f"invalid_{name}")
    return value


def valid_id(value):
    return type(value) is str and ID.fullmatch(value) and value.upper() not in RESERVED


def valid_sha(value):
    return type(value) is str and DIGEST.fullmatch(value)


def valid_rel(value: Any) -> bool:
    if type(value) is not str or len(value) > 512 or not value:
        return False
    parts = value.split("/")
    return all(PART.fullmatch(p) and not p.endswith(".") and p.split(".")[0].upper() not in RESERVED for p in parts)


def validate_paths(paths):
    folded = [p.casefold() for p in paths]
    require(len(set(folded)) == len(folded), "case_colliding_paths")
    for a in folded:
        require(not any(b.startswith(a + "/") for b in folded if b != a), "file_directory_collision")


def check_schema_def(schema, depth=0):
    require(depth <= 12, "schema_too_deep")
    obj(schema, {"type", "properties", "required", "additionalProperties", "items", "enum"}, {"type"})
    kind = schema["type"]
    require(type(kind) is str and kind in TYPES, "unsupported_schema_type")
    for key in ("properties", "required", "additionalProperties"):
        require(key not in schema or kind == "object", "incompatible_schema_keyword")
    require("items" not in schema or kind == "array", "incompatible_schema_keyword")
    if kind == "object":
        props = schema.get("properties", {})
        req = schema.get("required", [])
        require(type(props) is dict and all(type(k) is str for k in props), "invalid_schema_properties")
        require(type(req) is list and all(type(k) is str and k in props for k in req) and len(set(req)) == len(req), "invalid_schema_required")
        require(type(schema.get("additionalProperties", False)) is bool, "invalid_schema_additional")
        for child in props.values():
            check_schema_def(child, depth + 1)
    if "items" in schema:
        check_schema_def(schema["items"], depth + 1)
    if "enum" in schema:
        require(type(schema["enum"]) is list and bool(schema["enum"]), "invalid_schema_enum")
        canonical(schema["enum"])


def schema_valid(value, schema, depth=0):
    if depth > 64:
        return False
    kind = schema["type"]
    actual = {
        "object": lambda x: type(x) is dict, "array": lambda x: type(x) is list,
        "string": lambda x: type(x) is str, "integer": lambda x: type(x) is int or (type(x) is Decimal and x.is_finite() and x == x.to_integral_value()),
        "number": lambda x: type(x) is int or (type(x) is Decimal and x.is_finite()), "boolean": lambda x: type(x) is bool,
        "null": lambda x: x is None,
    }
    if not actual[kind](value):
        return False
    if "enum" in schema and canonical(value) not in [canonical(v) for v in schema["enum"]]:
        return False
    if kind == "object":
        props = schema.get("properties", {})
        if not set(schema.get("required", [])) <= set(value):
            return False
        if not schema.get("additionalProperties", False) and not set(value) <= set(props):
            return False
        return all(schema_valid(value[k], s, depth + 1) for k, s in props.items() if k in value)
    if kind == "array" and "items" in schema:
        return all(schema_valid(item, schema["items"], depth + 1) for item in value)
    return True


def validate_plan(plan):
    obj(plan, {"version", "max_attempts", "max_input_bytes", "max_output_bytes", "max_run_seconds", "route", "actions", "tasks"}, {"version", "tasks"})
    require(type(plan["version"]) is int and plan["version"] == 1, "unsupported_plan_version")
    attempts = integer(plan.get("max_attempts", 3), 1, 3, "max_attempts")
    integer(plan.get("max_input_bytes", 262144), 1, 10485760, "max_input_bytes")
    integer(plan.get("max_output_bytes", 262144), 1, 10485760, "max_output_bytes")
    integer(plan.get("max_run_seconds", 300), 1, 86400, "max_run_seconds")
    if "route" in plan:
        route = plan["route"]
        obj(route, {"provider", "model", "configuration_id"}, {"provider", "model", "configuration_id"})
        require(all(type(value) is str and 0 < len(value) <= 128 for value in route.values()), "invalid_route")
    actions = plan.get("actions", {})
    require(type(actions) is dict and len(actions) <= 128, "invalid_actions")
    for name, action in actions.items():
        require(valid_id(name), "invalid_action_id")
        obj(action, {"kind"}, {"kind"})
        require(action["kind"] in ("verify_inputs", "verify_dependencies", "verify_outputs"), "unsupported_action_kind")
    tasks = plan["tasks"]
    require(type(tasks) is list and 0 < len(tasks) <= 1000, "invalid_tasks")
    ids = set()
    folded = set()
    for task in tasks:
        obj(task, {"id", "instructions", "depends_on", "inputs", "outputs", "allowed_actions", "max_attempts", "rules", "timeout_sec"}, {"id", "instructions", "outputs"})
        tid = task["id"]
        require(valid_id(tid) and tid.casefold() not in folded, "duplicate_or_invalid_task_id")
        ids.add(tid)
        folded.add(tid.casefold())
        require(type(task["instructions"]) is str and 0 < len(task["instructions"]) <= 32768, "invalid_instructions")
        integer(task.get("max_attempts", attempts), 1, attempts, "task_attempts")
        integer(task.get("timeout_sec", 60), 1, 300, "task_timeout")
        for key in ("depends_on", "allowed_actions"):
            vals = task.get(key, [])
            require(type(vals) is list and all(valid_id(v) for v in vals) and len(vals) == len(set(vals)), "invalid_task_list")
        require(set(task.get("allowed_actions", [])) <= set(actions), "unknown_allowed_action")
        inputs = task.get("inputs", {})
        require(type(inputs) is dict and len(inputs) <= 128, "invalid_inputs")
        require(all(valid_rel(path) and valid_sha(sha) for path, sha in inputs.items()), "invalid_input_pin")
        validate_paths(inputs)
        outputs = task["outputs"]
        require(type(outputs) is dict and 0 < len(outputs) <= 128, "invalid_outputs")
        for path, spec in outputs.items():
            require(valid_rel(path), "invalid_output_path")
            obj(spec, {"format", "sha256", "schema", "nonempty"}, {"format"})
            require(spec["format"] in ("text", "json"), "invalid_output_format")
            require("sha256" not in spec or valid_sha(spec["sha256"]), "invalid_output_hash")
            require(type(spec.get("nonempty", True)) is bool, "invalid_nonempty")
            if "schema" in spec:
                require(spec["format"] == "json", "schema_requires_json")
                check_schema_def(spec["schema"])
        validate_paths(outputs)
        rules = task.get("rules", [])
        require(type(rules) is list and len(rules) <= 64, "invalid_rules")
        for rule in rules:
            obj(rule, {"kind", "input", "input_pointer", "output", "output_pointer", "item_pointer"}, {"kind", "input", "input_pointer", "output", "output_pointer"})
            require(rule["kind"] in ("equals_input", "sum_input_items"), "unsupported_rule")
            require(rule["input"] in inputs and rule["output"] in outputs and outputs[rule["output"]]["format"] == "json", "rule_reference_not_declared")
            require(all(type(rule[k]) is str and (rule[k] == "" or rule[k].startswith("/")) and len(rule[k]) <= 512 for k in ("input_pointer", "output_pointer")), "invalid_rule_pointer")
            require(("item_pointer" in rule) == (rule["kind"] == "sum_input_items"), "invalid_rule_item_pointer")
            if "item_pointer" in rule:
                require(type(rule["item_pointer"]) is str and (rule["item_pointer"] == "" or rule["item_pointer"].startswith("/")), "invalid_rule_pointer")
    deps = {t["id"]: set(t.get("depends_on", [])) for t in tasks}
    require(all(ds <= ids and tid not in ds for tid, ds in deps.items()), "missing_or_self_dependency")
    # Kahn's algorithm; deterministic ordering remains original plan order.
    ready = [tid for tid, ds in deps.items() if not ds]
    seen = set()
    while ready:
        tid = ready.pop()
        if tid in seen:
            continue
        seen.add(tid)
        ready.extend(k for k, ds in deps.items() if tid in ds and ds <= seen)
    require(seen == ids, "dependency_cycle")
    return plan


def pointer(value, path):
    if path == "":
        return value
    for part in path.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        if type(value) is list:
            if not re.fullmatch(r"0|[1-9][0-9]*", part):
                raise ValueError("invalid_array_pointer")
            value = value[int(part)]
        elif type(value) is dict:
            value = value[part]
        else:
            raise ValueError("invalid_pointer")
    return value


def checked_path(base: Path, rel: str) -> Path:
    if not valid_rel(rel):
        raise Fault("forbidden_path")
    path = base.joinpath(*PurePosixPath(rel).parts)
    for item in [base, *base.parents, path, *[x for x in path.parents if x != base and base in x.parents]]:
        if item.is_symlink():
            raise Fault("symlink_refused")
    return path


def absolute_path(path: Path) -> Path:
    # Do not resolve away symlinks before checking.
    p = Path(os.path.abspath(path))
    if any(q.is_symlink() for q in (p, *p.parents)):
        raise Fault("symlink_root_refused")
    return p


def read_bounded(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise Fault("expected_regular_file_missing")
    if path.stat().st_size > limit:
        raise Fault("file_size_limit")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise Fault("file_size_limit")
    return data


def sync_dir(path: Path):
    if os.name == "nt":
        return  # Atomic rename; Python's standard library cannot fsync directories on Windows.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_file(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    sync_dir(path.parent)


def atomic_json(path: Path, data: Any):
    if path.is_symlink():
        raise Fault("symlink_refused")
    fd, temp = tempfile.mkstemp(prefix=".state-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(canonical(data) + b"\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
        sync_dir(path.parent)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


class RunLock:
    """Separate SQLite database for process lock. The OS releases it after a crash."""
    def __init__(self, path: Path):
        if path.is_symlink():
            raise Fault("symlink_lock_refused")
        self.conn = sqlite3.connect(path, timeout=0.0)
        try:
            self.conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            self.conn.close()
            raise Fault("run_already_locked") from exc

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.conn.rollback()
        self.conn.close()


class Runner:
    """Run one task at a time, with checkpointed state and immutable PASS directories."""

    def __init__(self, plan: dict, input_root: Path, run_dir: Path, worker: Worker, enable_commands=False, worker_identity="python-api"):
        self.plan = validate_plan(plan)
        # Plan is copied so trusted adapter cannot accidentally mutate the original.
        self.plan = strict_json(canonical(self.plan))
        self.sha = hash_bytes(canonical(self.plan))
        self.inputs = absolute_path(input_root)
        self.root = absolute_path(run_dir)
        if self.inputs == self.root or self.inputs in self.root.parents or self.root in self.inputs.parents:
            raise ContractError("separate_input_and_run_roots_required")
        if not self.inputs.is_dir():
            raise ContractError("input_root_missing")
        self.root.mkdir(parents=True, exist_ok=True)
        self.artifacts = self.root / "artifacts"
        if self.artifacts.is_symlink():
            raise Fault("symlink_artifact_root")
        self.artifacts.mkdir(exist_ok=True)
        self.path = self.root / "state.json"
        self.worker = worker
        self.enable_commands = enable_commands
        require(type(worker_identity) is str and 0 < len(worker_identity) <= 256, "invalid_worker_identity")
        self.worker_identity = worker_identity
        self.tasks = {t["id"]: t for t in self.plan["tasks"]}
        self.input_limit = self.plan.get("max_input_bytes", 262144)
        self.output_limit = self.plan.get("max_output_bytes", 262144)

    def load(self):
        if self.path.exists() or self.path.is_symlink():
            state = strict_json(read_bounded(self.path, 32 * 1024 * 1024))
            if state.get("verifier_version") != VERSION:
                raise Fault("verifier_version_changed_fresh_run_required")
            if state.get("contract_sha256") != self.sha or state.get("commands_enabled") != self.enable_commands or state.get("worker_identity") != self.worker_identity:
                raise Fault("contract_or_execution_policy_changed")
            if set(state["tasks"]) != set(self.tasks):
                raise Fault("state_task_set_changed")
            for tid, rec in state["tasks"].items():
                if rec.get("status") not in STATES or type(rec.get("attempt")) is not int or not 0 <= rec["attempt"] <= self.max_attempts(tid):
                    raise Fault("invalid_state")
            self.state = state
        else:
            self.state = {
                "version": 1,
                "verifier_version": VERSION,
                "contract_sha256": self.sha,
                "commands_enabled": self.enable_commands,
                "worker_identity": self.worker_identity,
                "created_at": utc(),
                "tasks": {tid: {"status": "PENDING", "attempt": 0, "history": [], "effect_started": False} for tid in self.tasks},
            }
            self.save()

    def save(self):
        atomic_json(self.path, self.state)

    def max_attempts(self, tid):
        return self.tasks[tid].get("max_attempts", self.plan.get("max_attempts", 3))

    def event(self, tid, status, reason, **extra):
        rec = self.state["tasks"][tid]
        rec["status"] = status
        rec["reason"] = reason
        rec.update(extra)
        rec["history"].append({"at": utc(), "status": status, "attempt": rec["attempt"], "reason": reason})
        self.save()

    def artifact_dir(self, tid):
        return checked_path(self.artifacts, tid)

    def verify_receipt(self, tid, expected_hash=None):
        base = self.artifact_dir(tid)
        if not base.is_dir() or base.is_symlink():
            raise Fault("artifact_missing")
        receipt_path = base / "_receipt.json"
        raw = read_bounded(receipt_path, 1048576)
        actual = hash_bytes(raw)
        if expected_hash is not None and expected_hash != actual:
            raise Fault("receipt_hash_mismatch")
        receipt = strict_json(raw)
        if (receipt.get("verifier_version") != VERSION or receipt.get("task_id") != tid or receipt.get("contract_sha256") != self.sha
                or receipt.get("attempt") != self.state["tasks"][tid]["attempt"]
                or set(receipt.get("outputs", {})) != set(self.tasks[tid]["outputs"])):
            raise Fault("receipt_binding_mismatch")
        expect = set(self.tasks[tid]["outputs"]) | {"_receipt.json"}
        found = set()
        for p in base.rglob("*"):
            if p.is_symlink():
                raise Fault("artifact_symlink")
            if p.is_file():
                found.add(p.relative_to(base).as_posix())
            elif not p.is_dir():
                raise Fault("artifact_nonregular")
        if found != expect:
            raise Fault("artifact_output_set_mismatch")
        result = {}
        for rel, record in receipt["outputs"].items():
            data = read_bounded(checked_path(base, rel), self.output_limit)
            if hash_bytes(data) != record.get("sha256") or len(data) != record.get("bytes"):
                raise Fault("artifact_hash_mismatch")
            self.validate_output(rel, data, self.tasks[tid]["outputs"][rel])
            result[rel] = data.decode("utf-8")
        allowed = set(self.tasks[tid].get("allowed_actions", []))
        if (type(receipt.get("actions")) is not list or any(type(a) is not str or a not in allowed for a in receipt["actions"])
                or len(set(receipt["actions"])) != len(receipt["actions"])
                or (receipt["actions"] and not self.enable_commands)):
            raise Fault("receipt_action_mismatch")
        inputs = self.read_inputs(tid)
        self.check_rules(tid, {k: v.encode("utf-8") for k, v in result.items()}, inputs)
        return actual, result

    def recover(self):
        for tid, rec in self.state["tasks"].items():
            try:
                final = self.artifact_dir(tid)
            except Fault:
                self.event(tid, "BLOCKED", "artifact_path_invalid")
                continue
            if rec["status"] in {"PASS", "RUNNING"}:
                if final.exists():
                    try:
                        actual, _ = self.verify_receipt(tid, rec.get("receipt_sha256") if rec["status"] == "PASS" else None)
                        if rec["status"] == "RUNNING":
                            self.event(tid, "PASS", "recovered_committed_artifact", receipt_sha256=actual)
                        continue
                    except (Fault, ContractError, OSError, ValueError, TypeError, KeyError, UnicodeError):
                        self.event(tid, "BLOCKED", "artifact_integrity_failure")
                        continue
                if rec["status"] == "PASS":
                    self.event(tid, "BLOCKED", "passed_artifact_missing")
                elif rec.get("effect_started"):
                    self.event(tid, "BLOCKED", "interrupted_action_reconcile_manually")
                elif rec["attempt"] < self.max_attempts(tid):
                    self.event(tid, "PENDING", "interrupted_worker_retry")
                else:
                    self.event(tid, "BLOCKED", "interrupted_attempt_budget_exhausted")
            elif rec["status"] == "PENDING" and final.exists():
                self.event(tid, "BLOCKED", "unexpected_existing_artifact")
        # Invalidate previously passed downstream results on resume if their parents lost integrity.
        changed = True
        while changed:
            changed = False
            for tid, task in self.tasks.items():
                rec = self.state["tasks"][tid]
                if rec["status"] == "PASS" and any(self.state["tasks"][d]["status"] != "PASS" for d in task.get("depends_on", [])):
                    self.event(tid, "BLOCKED", "dependency_integrity_invalidated")
                    changed = True

    def validate_output(self, rel, data, spec):
        if spec.get("nonempty", True) and not data:
            raise Fault("empty_output", retry=True)
        if "sha256" in spec and hash_bytes(data) != spec["sha256"]:
            raise Fault("output_hash_mismatch")
        try:
            text = data.decode("utf-8")
            if spec["format"] == "json":
                value = strict_json(text)
                if "schema" in spec and not schema_valid(value, spec["schema"]):
                    raise Fault("output_schema_mismatch")
        except (UnicodeError, ValueError, ContractError, RecursionError, OverflowError) as exc:
            raise Fault("invalid_output_encoding_or_json") from exc

    def read_inputs(self, tid):
        task = self.tasks[tid]
        total = 0
        inputs = {}
        for rel, sha in task.get("inputs", {}).items():
            data = read_bounded(checked_path(self.inputs, rel), self.input_limit)
            total += len(data)
            if total > self.input_limit:
                raise Fault("input_context_limit")
            if hash_bytes(data) != sha:
                raise Fault("input_hash_mismatch")
            try:
                inputs[rel] = {"sha256": sha, "text": data.decode("utf-8")}
            except UnicodeError as exc:
                raise Fault("input_non_utf8") from exc
        return inputs

    def check_rules(self, tid, outputs, inputs):
        for rule in self.tasks[tid].get("rules", []):
            try:
                given = pointer(strict_json(inputs[rule["input"]]["text"]), rule["input_pointer"])
                found = pointer(strict_json(outputs[rule["output"]]), rule["output_pointer"])
                if rule["kind"] == "equals_input":
                    ok = canonical(given) == canonical(found)
                else:
                    if type(given) is not list or type(found) not in (int, Decimal, str):
                        raise ValueError("sum_rule_type")
                    terms = [pointer(value, rule["item_pointer"]) for value in given]
                    if any(type(v) not in (int, Decimal, str) for v in terms):
                        raise ValueError("sum_rule_type")
                    def exact_decimal(value):
                        return Fraction(bounded_decimal(str(value)))
                    actual = exact_decimal(found)
                    expected = sum((exact_decimal(v) for v in terms), Fraction(0))
                    ok = actual == expected
                if not ok:
                    raise Fault("source_ground_truth_mismatch")
            except (ValueError, KeyError, IndexError, InvalidOperation, TypeError, OverflowError, RecursionError) as exc:
                raise Fault("source_rule_invalid_or_mismatch") from exc

    def context(self, tid):
        task = self.tasks[tid]
        inputs = self.read_inputs(tid)
        total = sum(len(v["text"].encode("utf-8")) for v in inputs.values())
        deps = {}
        for dep in task.get("depends_on", []):
            rec = self.state["tasks"][dep]
            receipt, files = self.verify_receipt(dep, rec["receipt_sha256"])
            total += sum(len(v.encode("utf-8")) for v in files.values())
            if total > self.input_limit:
                raise Fault("input_context_limit")
            deps[dep] = {"receipt_sha256": receipt, "outputs": files}
        history = self.state["tasks"][tid]["history"]
        prior = next((e["reason"] for e in reversed(history) if e["status"] == "PENDING"), None)
        return {
            "task_id": tid, "attempt": self.state["tasks"][tid]["attempt"],
            "instructions": task["instructions"], "contract_sha256": self.sha,
            "inputs": inputs, "dependencies": deps, "expected_outputs": task["outputs"],
            "allowed_actions": task.get("allowed_actions", []), "previous_retry_reason": prior,
            "route": self.plan.get("route"), "timeout_sec": min(task.get("timeout_sec", 60), max(1, int(self.deadline - time.monotonic()))),
        }

    def proposal(self, tid, proposal):
        if proposal is None:
            raise Fault("worker_stopped_without_output", retry=True)
        if type(proposal) is not dict:
            raise Fault("invalid_proposal", retry=True)
        if "blocked" in proposal:
            if set(proposal) != {"blocked"} or proposal["blocked"] not in ("owner_permission_required", "provider_unavailable", "missing_required_source"):
                raise Fault("invalid_block_reason")
            raise Fault(proposal["blocked"])
        if not set(proposal) <= {"outputs", "actions", "usage"}:
            raise Fault("unexpected_proposal_field")
        if "outputs" not in proposal or type(proposal["outputs"]) is not dict:
            raise Fault("outputs_missing", retry=True)
        task = self.tasks[tid]
        outputs = proposal["outputs"]
        if set(outputs) - set(task["outputs"]):
            raise Fault("undeclared_output_refused")
        if set(outputs) != set(task["outputs"]):
            raise Fault("incomplete_output_set", retry=True)
        data = {}
        total = 0
        for rel, value in outputs.items():
            if type(value) is not str:
                raise Fault("output_must_be_utf8_text")
            try:
                data[rel] = value.encode("utf-8")
            except UnicodeError as exc:
                raise Fault("invalid_output_encoding") from exc
            total += len(data[rel])
            if total > self.output_limit:
                raise Fault("output_size_limit")
            self.validate_output(rel, data[rel], task["outputs"][rel])
        self.check_rules(tid, data, self.read_inputs(tid))
        actions = proposal.get("actions", [])
        if (type(actions) is not list or any(type(a) is not str or a not in task.get("allowed_actions", []) for a in actions)
                or len(set(actions)) != len(actions)):
            raise Fault("unapproved_action_refused")
        if actions and not self.enable_commands:
            raise Fault("commands_disabled")
        usage = proposal.get("usage", {})
        if type(usage) is not dict or set(usage) - {"input_tokens", "output_tokens"} or any(type(v) is not int or v < 0 for v in usage.values()):
            raise Fault("invalid_reported_usage")
        return data, actions, usage

    def perform_actions(self, tid, actions, data):
        # Only these compiled-in, deterministic, read-only commands exist.
        # No arbitrary argv, shell, tool dispatch or network action.
        for name in actions:
            rec = self.state["tasks"][tid]
            kind = self.plan["actions"][name]["kind"]
            if kind == "verify_inputs":
                self.read_inputs(tid)
            elif kind == "verify_dependencies":
                for dep in self.tasks[tid].get("depends_on", []):
                    self.verify_receipt(dep, self.state["tasks"][dep]["receipt_sha256"])
            elif kind == "verify_outputs":
                for rel, content in data.items():
                    self.validate_output(rel, content, self.tasks[tid]["outputs"][rel])
            else:
                raise Fault("unsupported_action_kind")
            rec.setdefault("completed_actions", []).append(name)
            self.save()

    def publish(self, tid, data, actions):
        final = self.artifact_dir(tid)
        if final.exists():
            raise Fault("unexpected_existing_artifact")
        stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=self.artifacts))
        for rel, content in data.items():
            write_file(checked_path(stage, rel), content)
        receipt = {"task_id": tid, "verifier_version": VERSION, "contract_sha256": self.sha, "attempt": self.state["tasks"][tid]["attempt"],
                   "finished_at": utc(), "actions": actions,
                   "outputs": {k: {"sha256": hash_bytes(v), "bytes": len(v)} for k, v in data.items()}}
        raw = canonical(receipt) + b"\n"
        write_file(stage / "_receipt.json", raw)
        # Atomic publish; only a complete/verified receipt may recover an interrupted commit.
        sync_dir(stage)
        os.rename(stage, final)
        sync_dir(self.artifacts)
        actual, _ = self.verify_receipt(tid, hash_bytes(raw))
        return actual

    def run_task(self, tid):
        rec = self.state["tasks"][tid]
        if rec["attempt"] >= self.max_attempts(tid):
            self.event(tid, "BLOCKED", "attempt_budget_exhausted")
            return
        # Validate all file/dependency pins before dispatch. No model call is charged on invalid inputs.
        try:
            ctx = self.context(tid)
        except (Fault, ContractError, OSError, ValueError, TypeError, KeyError) as exc:
            self.event(tid, "BLOCKED", exc.code if isinstance(exc, Fault) else "input_validation_failure")
            return
        rec["attempt"] += 1
        ctx["attempt"] = rec["attempt"]
        self.event(tid, "RUNNING", "dispatch")
        started = time.monotonic()
        try:
            response = self.worker(strict_json(canonical(ctx)))
            if type(response) is dict:
                usage = response.get("usage", {})
                if type(usage) is dict and not set(usage) - {"input_tokens", "output_tokens"} and all(type(v) is int and v >= 0 for v in usage.values()) and usage:
                    rec.setdefault("reported_usage", []).append(usage)
                    self.save()
            if time.monotonic() > self.deadline or time.monotonic() - started > ctx["timeout_sec"]:
                raise Fault("worker_returned_after_deadline")
            data, actions, _ = self.proposal(tid, response)
            self.perform_actions(tid, actions, data)
            receipt = self.publish(tid, data, actions)
            elapsed = Decimal(str(round(time.monotonic() - started, 6)))
            self.event(tid, "PASS", "verified_artifact", receipt_sha256=receipt,
                       last_attempt_seconds=elapsed, total_attempt_seconds=rec.get("total_attempt_seconds", 0) + elapsed)
        except TransientWorkerError:
            self.fail(tid, Fault("transient_worker_error", retry=True), started)
        except Fault as exc:
            self.fail(tid, exc, started)
        except Exception:
            # Unknown errors are not guessed safe for replay; no source/credential content logged.
            self.fail(tid, Fault("unexpected_runtime_error"), started)

    def fail(self, tid, fault, started):
        rec = self.state["tasks"][tid]
        try:
            final_exists = self.artifact_dir(tid).exists()
        except Fault:
            self.event(tid, "BLOCKED", "artifact_path_invalid")
            return
        if final_exists:
            # A commit may have happened immediately before an exception; do not replay it.
            self.event(tid, "BLOCKED", "artifact_commit_uncertain", last_attempt_seconds=Decimal(str(round(time.monotonic() - started, 6))))
            return
        same_failure = any(e["status"] == "PENDING" and e["reason"] == fault.code for e in rec["history"])
        retry = fault.retry and not same_failure and not rec.get("effect_started") and rec["attempt"] < self.max_attempts(tid)
        elapsed = Decimal(str(round(time.monotonic() - started, 6)))
        self.event(tid, "PENDING" if retry else "BLOCKED", fault.code if not same_failure else "repeated_failure_circuit_breaker:" + fault.code,
                   last_attempt_seconds=elapsed, total_attempt_seconds=rec.get("total_attempt_seconds", 0) + elapsed)

    def requeue_permission_hold(self, tid):
        # This is an operator-requested re-dispatch, NOT proof or a grant of permission.
        # The trusted adapter must still check the actual external authority, if any.
        if tid not in self.tasks:
            raise Fault("unknown_requeue_task")
        rec = self.state["tasks"][tid]
        if (rec["status"] != "BLOCKED" or rec.get("reason") != "owner_permission_required"
                or rec.get("effect_started") or rec["attempt"] >= self.max_attempts(tid) or self.artifact_dir(tid).exists()):
            raise Fault("requeue_not_eligible")
        self.event(tid, "PENDING", "operator_requeue_request_not_authorization")
        affected = {tid}
        changed = True
        while changed:
            changed = False
            for child, task in self.tasks.items():
                if child in affected or not any(dep in affected for dep in task.get("depends_on", [])):
                    continue
                affected.add(child)
                changed = True
        changed = True
        while changed:
            changed = False
            for child in (k for k in self.tasks if k in affected and k != tid):
                rec = self.state["tasks"][child]
                if (rec["status"] == "SKIPPED_DEP" and not self.artifact_dir(child).exists()
                        and all(self.state["tasks"][dep]["status"] not in {"BLOCKED", "SKIPPED_DEP"} for dep in self.tasks[child].get("depends_on", []))):
                    self.event(child, "PENDING", "dependency_requeue_request")
                    changed = True

    def run(self, requeue_blocked=None):
        with RunLock(self.root / "run.lock.sqlite"):
            self.load()
            self.deadline = time.monotonic() + self.plan.get("max_run_seconds", 300)
            self.recover()
            if requeue_blocked is not None:
                self.requeue_permission_hold(requeue_blocked)
            while True:
                progressed = False
                for tid, task in self.tasks.items():
                    rec = self.state["tasks"][tid]
                    if rec["status"] != "PENDING":
                        continue
                    deps = [self.state["tasks"][d]["status"] for d in task.get("depends_on", [])]
                    if any(d in {"BLOCKED", "SKIPPED_DEP"} for d in deps):
                        self.event(tid, "SKIPPED_DEP", "dependency_blocked")
                        progressed = True
                    elif all(d == "PASS" for d in deps):
                        if time.monotonic() >= self.deadline:
                            self.event(tid, "BLOCKED", "run_deadline_exhausted")
                        else:
                            self.run_task(tid)
                        progressed = True
                if not progressed:
                    break
            if not all(r["status"] in TERMINAL for r in self.state["tasks"].values()):
                raise Fault("queue_not_terminal")
            return summary(self.state)


def summary(state):
    if state.get("verifier_version") != VERSION:
        raise Fault("verifier_version_changed_fresh_run_required")
    records = state["tasks"]
    counts = {s: sum(r["status"] == s for r in records.values()) for s in sorted(STATES)}
    attempts = sum(r["attempt"] for r in records.values())
    reported = {"input_tokens": 0, "output_tokens": 0}
    reports = 0
    for r in records.values():
        for usage in r.get("reported_usage", []):
            if usage:
                reports += 1
                for key in reported:
                    reported[key] += usage.get(key, 0)
    seconds = sum(r.get("total_attempt_seconds", 0) for r in records.values())
    return {"verifier_version": VERSION, "contract_sha256": state["contract_sha256"], "state_counts": counts, "attempts": attempts,
            "measured_attempt_seconds": round(seconds, 6),
            "seconds_per_verified_artifact": round(Decimal(seconds) / Decimal(counts["PASS"]), 6) if counts["PASS"] else None,
            "retries": sum(max(0, r["attempt"] - 1) for r in records.values()),
            "first_attempt_pass": sum(r["status"] == "PASS" and r["attempt"] == 1 for r in records.values()),
            "provider_reported_usage": reported if reports else None, "usage_reports": reports,
            "all_pass": counts["PASS"] == len(records),
            "tasks": {tid: {k: r.get(k) for k in ("status", "attempt", "reason", "receipt_sha256", "last_attempt_seconds")}
                      for tid, r in records.items()}}


def fixture_worker(fixture):
    require(type(fixture) is dict and all(type(v) is list for v in fixture.values()), "invalid_fixture")
    def worker(ctx):
        responses = fixture.get(ctx["task_id"], [])
        if ctx["attempt"] > len(responses):
            return None
        answer = responses[ctx["attempt"] - 1]
        if type(answer) is dict and set(answer) == {"fixture_error"}:
            if answer["fixture_error"] == "transient":
                raise TransientWorkerError
            raise Fault("fixture_hard_error")
        return answer
    return worker


def main(argv=None):
    parser = argparse.ArgumentParser(prog="llm-reliability-kit", description="Offline provider-neutral task reliability harness")
    commands = parser.add_subparsers(dest="cmd", required=True)
    val = commands.add_parser("validate")
    val.add_argument("plan", type=Path)
    status = commands.add_parser("status", help="Report recorded state; run again to re-verify artifacts")
    status.add_argument("--run-dir", type=Path, required=True)
    run = commands.add_parser("run")
    run.add_argument("plan", type=Path)
    run.add_argument("--input-root", type=Path, required=True)
    run.add_argument("--run-dir", type=Path, required=True)
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument("--fixture", type=Path, help="Trusted offline fixture of untrusted worker proposals")
    source.add_argument("--adapter", help="Trusted Python module:function; user-installed code, never model-supplied")
    run.add_argument("--requeue-blocked", metavar="TASK", help="Operator requests retry of an eligible permission hold; not an authorization grant")
    run.add_argument("--enable-commands", action="store_true", help="Opt in to the plan’s built-in deterministic read-only commands (no shell)")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "status":
            print(canonical(summary(strict_json(read_bounded(absolute_path(args.run_dir) / "state.json", 32 * 1024 * 1024)))).decode("utf-8"))
            return 0
        plan = validate_plan(strict_json(read_bounded(absolute_path(args.plan), 4 * 1024 * 1024)))
        if args.cmd == "validate":
            print(json.dumps({"valid": True, "contract_sha256": hash_bytes(canonical(plan))}))
            return 0
        if args.fixture:
            fixture_raw = read_bounded(absolute_path(args.fixture), 16 * 1024 * 1024)
            adapter = fixture_worker(strict_json(fixture_raw))
            worker_identity = "fixture:" + hash_bytes(fixture_raw)
        else:
            mod, separator, name = args.adapter.partition(":")
            require(bool(separator and mod and name), "invalid_adapter")
            adapter = getattr(importlib.import_module(mod), name)
            require(callable(adapter), "adapter_not_callable")
            worker_identity = "trusted-adapter:" + args.adapter
        result = Runner(plan, args.input_root, args.run_dir, adapter, args.enable_commands, worker_identity).run(requeue_blocked=args.requeue_blocked)
        print(canonical(result).decode("utf-8"))
        return 0 if result["all_pass"] else 2
    except (ContractError, Fault, ValueError, OSError, KeyError, TypeError, ImportError, AttributeError, sqlite3.Error, RecursionError, OverflowError) as exc:
        # Do not echo arbitrary paths, provider messages or file contents.
        print(json.dumps({"error": exc.code if isinstance(exc, Fault) else str(exc) if isinstance(exc, ContractError) else "invalid_input_or_runtime"}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
