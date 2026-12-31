# LLM Reliability Kit

**Define once. Run reliably. Verify every result.**

A local-first, provider-neutral reliability harness for structured AI workflows. It is **not an LLM** and does not promise that models are factually correct. An untrusted model proposal is accepted only after deterministic contract, artifact, and source checks. If a task stops early, the harness uses bounded retry. If a permission is missing, it marks only affected dependencies as blocked and still runs independent work.

**Early alpha v0.1.1** · Local-first · Python 3.10+ · Apache-2.0

This release demonstrates a reusable offline reliability engine, CLI and local GUI. It is an experimental developer tool, not a security sandbox, certified factual validator, native OS installer, or a bundled LLM/API service. No live provider integration has been certified. v0.1.1 supersedes v0.1.0: exact numeric validation fixed; start a fresh run, do not trust or reuse earlier verifier receipts.

![Verified offline queue demo: three accepted independent tasks, one permission hold and one skipped dependent](docs/demo-queue.png)

## Try it offline

Python 3.10+; no runtime third-party dependencies. From the extracted source directory:

```sh
python -m reliability_kit validate examples/queue/plan.json
python -m reliability_kit run examples/queue/plan.json --input-root examples/queue/inputs --run-dir runs/queue --fixture examples/queue/fixture.json
python -m reliability_kit status --run-dir runs/queue
```

The queue example deliberately exits **2**, because one permission gate is BLOCKED and its dependent task is SKIPPED_DEP. Its three independent workflow tasks still PASS. Run the same command again to verify exact replay: no worker calls, no overwritten artifacts, no duplicate effects. Exit 0 means all tasks PASS; 1 means invalid setup/runtime; 2 means terminal batch with one or more HOLD/blocked results.

The toy gate can then be explicitly requeued without repeating the three independent tasks:

```sh
python -m reliability_kit run examples/queue/plan.json --input-root examples/queue/inputs --run-dir runs/queue --fixture examples/queue/fixture.json --requeue-blocked owner-gate
```

This is only a synthetic demonstration of an operator redispatch request. It does **not** confer any actual permission; in a real integration the adapter is responsible for authentic authority checks.

Try other fixtures by replacing every occurrence of `queue` with `invoice` or `report`; use a separate `runs/<name>` folder.

### GUI (same engine)

```sh
python -m reliability_kit gui --work-dir runs/gui
```

A private browser UI opens on 127.0.0.1. Select a synthetic template, preview the task contract, run and see per-task results and accepted files. You may edit the text inputs or mock worker proposals. The GUI is offline-only, with no credentials, remote API, shell or external posting. Use Ctrl+C to stop the loopback server.

For the bundled portable Python zipapp, replace `python -m reliability_kit` with `python llm-reliability-kit-0.1.1.pyz`. A Python runtime must already be installed; it is not an OS-native standalone binary. See [installation guide](docs/INSTALL.md).

## What is verified

| Feature | MVP evidence |
|---|---|
| Versioned contract, dependency graph, input SHA-256 | Offline positive/negative tests |
| Deterministic JSON subset, exact output sets, full SHA-256, lossless Decimal source equality and rational sum | Offline tests, invoice and report templates |
| Retry, fail-skip, repeated-error circuit breaker | Real CLI fixture and tests |
| Durable checkpoint; lock; recovery of committed artifact; exact replay and tamper rejection | Offline tests |
| Model proposal cannot write arbitrary files or invoke arbitrary commands | Output paths and named read-only built-in action allowlist tested |
| Local loopback GUI | Real HTTP and Chromium UI run/replay/export; numeric editor boundary verified on cloud Linux |
| Live OpenAI, Anthropic, Gemini, Ollama | **UNVERIFIED**, no credentials/network used; trusted adapter interface available |
| Windows/Mac native packages/installer | **HOLD**, not built or tested on those OSs; portable Python source/zipapp verified in cloud Linux |

## Architecture

```
Trusted plan + pinned sources  ──> deterministic scheduler
                                    │ eligible task only
                                    ▼
                              trusted adapter
                                    │ untrusted proposal (data)
                                    ▼
                   output allowlist + schema + source/hash checks
                          │ PASS                    │ failure
                          ▼                         ▼
               atomic artifact + receipt     bounded retry or BLOCKED
                          │                         │
                       checkpoint       skip blocked dependencies only
```

A PASS means the declared checks passed, not universal truth or legal/compliance approval. The trusted Python adapter can execute arbitrary Python by virtue of being code you install; do not load a model-supplied module. It must enforce its own provider deadlines/quotas, data policy and OS sandboxing. The kit itself never invokes a shell, runs a downloaded program, opens a provider connection, or writes to an undeclared output path.

## Develop / integrate

```python
from pathlib import Path
from reliability_kit import Runner, TransientWorkerError

def trusted_adapter(context):
    # Use a provider SDK you have independently authorized/configured.
    # The SDK must honor context["timeout_sec"].
    # Only context["inputs"], explicit dependencies and the current instructions are passed.
    # Return proposed output bytes as UTF-8 strings, never shell/tool commands.
    return {"outputs": {"out.json": '{"ok":true}'}}

# plan = validated dictionary with task id, instructions, output rule, and exact source pins
# result = Runner(plan, Path("approved_inputs"), Path("runs/my_task"),
#                 trusted_adapter, worker_identity="vendor:model:adapter-v1").run()
```

Use explicit `route` metadata and a new run folder when provider/model/adapter configuration changes. Resume requires the same contract and worker identity. The GUI supports only the offline fixture adapter; arbitrary Python imports are never exposed in its API.

- [Architecture and contract](docs/ARCHITECTURE.md)
- [Privacy and security model](docs/SECURITY_MODEL.md)
- [Offline benchmark](docs/BENCHMARK.md)
- [Test report](docs/TEST_REPORT.md)
- [Maintenance and contribution workflow](docs/MAINTAINING.md)
- [Quick start in Thai, Korean, Japanese and Chinese](docs/QUICKSTART_MULTILINGUAL.md)

## License and contributions

Apache License 2.0. See [LICENSE](LICENSE), [NOTICE](NOTICE), and [third-party notices](THIRD_PARTY_NOTICES.md). No payment, registration, advertising, API key or telemetry is required for the offline examples.

Share reproducible examples and improvements through GitHub Issues and pull requests. Please do not include credentials, private input data or sensitive artifacts. Contributions should solve real reliability problems; see [CONTRIBUTING](CONTRIBUTING.md). Known limitations and release evidence are in [release status](docs/RELEASE_CHECKLIST.md). No claim of independent security certification or guaranteed model accuracy.
