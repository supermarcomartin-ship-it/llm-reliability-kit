# Engineering contract and state

The executable package implements the initial local-first reliability engine and offline UI. The core is Python standard library only.

## Trusted versus untrusted
- Trusted: plan, declared input root, run workspace, developer-installed adapter code and configuration. Do not accept these from a model or download.
- Untrusted: all input text/JSON and the returned worker proposal, including requests to execute commands or access files.
- Application enforces the precise output name set, refuses absolute/traversal/symlink paths, validates source and output hashes, strict UTF-8 and JSON, then publishes atomic task-owned directories containing `_receipt.json`.
- Single-machine SQLite exclusive transaction acts as a process lock; durable state written by atomic replace with fsync on files and POSIX directories. Neither state nor receipts are cryptographic signatures, or resistant to an attacker writing the owner's filesystem.
- Statuses: PENDING → RUNNING → PASS, or PENDING for bounded retry, BLOCKED on hard failure/timeout/permission/exhaustion. Dependents of a blocked task become SKIPPED_DEP; all other runnable tasks continue. PENDING is not successful.
- Before dispatch revalidate declared input pins and dependency receipts. On resume, PASS artifacts and inputs are checked again, and their previously accepted descendants are invalidated if provenance changed. A complete committed artifact can recover a crash between atomic directory publication and state transition. No automatic replay of ambiguous marked effects. A terminal BLOCKED/SKIPPED_DEP stays recorded by default. An explicit operator request can requeue only an eligible owner_permission_required HOLD, preserving already accepted independent artifacts and reopening only its eligible descendants. That request is **not permission proof**; the trusted adapter must still verify actual authority. Other hard failures require reconciliation or a fresh contract/run, never editing a receipt.
- Up to three attempts per task; same transient/incomplete failure twice stops that task. An elapsed-time budget per invocation prevents the next dispatch after exhaustion, including dependency checks. The adapter gets an advisory per-call timeout; this process cannot forcibly interrupt arbitrary trusted Python callbacks. A returned late response is refused. Use a provider SDK timeout and process isolation in real integration. No hard RAM cap or external process sandbox in v0.1.1.
- One task's context: current instructions, pinned inputs (UTF-8), direct dependencies, expected output criteria, allowed named commands, previous bounded retry reason. It does not append raw prior output logs.
- No live LLM integration by default. `--adapter module:function` explicitly loads trusted locally installed Python; never allow a model to choose the import path. Plan metadata and worker identity freeze the selected route. A custom adapter must call only user authorized provider and enforce data limits and API cost/timeout.
- Built-in read-only named commands are `verify_inputs`, `verify_dependencies`, `verify_outputs`. A plan may map approved action IDs to these definitions; `--enable-commands` enables them explicitly. Model-supplied action IDs must match the current task's allowlist, never execute arbitrary argv, shell, code, APIs, browser, payment or external actions. The GUI disables actions by default. These operations are not permission grants for external tools.
- A verified receipt binds canonical plan SHA-256, task id, attempt, exact output file SHA-256/byte length, selected approved action IDs, time. No fake external signer, model usage or facts.

## JSON contract

```json
{
  "version": 1,
  "max_attempts": 3,
  "max_input_bytes": 262144,
  "max_output_bytes": 262144,
  "max_run_seconds": 300,
  "route": {"provider":"offline-fixture","model":"synthetic","configuration_id":"demo-v1"},
  "actions": {"readback":{"kind":"verify_outputs"}},
  "tasks": [
    {
      "id": "one",
      "instructions": "Return the declared JSON",
      "depends_on": [],
      "inputs": {},
      "allowed_actions": ["readback"],
      "outputs": {
        "result.json": {
          "format":"json",
          "schema":{"type":"object","properties":{"ok":{"type":"boolean"}},"required":["ok"],"additionalProperties":false}
        }
      },
      "max_attempts":2,"timeout_sec":60
    }
  ]
}
```

Inputs map portable relative filenames to lowercase full SHA-256. Output text or JSON may declare exact full SHA-256, nonempty and JSON schema subset: type, object properties/required/additionalProperties (default false), array items and enum. Unknown keywords are refused. This is **not** a full JSON Schema implementation.

Two deterministic source rules in task `rules` are supported:
- `equals_input`: exact value comparison for JSON source pointer and JSON output pointer.
- `sum_input_items`: input pointer to list, item pointer to each amount, output pointer to declared total. Use decimal strings for currency. Source read is revalidated by pin. See `examples/invoice/plan.json` for exact fields.

Worker must return `{"outputs":{"result.json":"{\"ok\":true}"},"actions":[]}`, optionally provider-reported input/output token integers. Null or incomplete output is a bounded retry. `{"blocked":"owner_permission_required"}` is a typed HOLD; no automatic approval. Other accepted reasons are provider_unavailable and missing_required_source. Missing/invalid schema/hash/ground-truth values are hard failures.

Metrics: attempts, retries, first-attempt PASS, measured attempt seconds, seconds per verified artifact, state counts and explicitly provider-reported usage (null if unavailable). No fabricated USD cost.

### Exact numeric integrity (v0.1.1)
Source and worker numbers are parsed as bounded exact integer or Decimal, never binary float. Canonical JSON emits lossless plain decimal digits, normalizes mathematically equal integers/decimals (1 and 1.0) and differentiates booleans. Supported domain: integer at most 309 digits, decimal coefficient at most 400 digits, exponent and nonzero adjusted exponent within ±308. Outside-domain/nonfinite values are refused, never rounded to PASS. Exact source sums use rational arithmetic. Direct Python API plans must use integers, Decimal or exact JSON via strict_json; binary floats are refused. Browser custom editors send raw JSON text to avoid JavaScript numeric rounding. Verifier version is bound to checkpoints and receipts: v0.1.0 or missing-version acceptance cannot resume or display an unsafe prior PASS in v0.1.1. Retain the old archive only as superseded evidence; use a fresh run directory.
