# Offline fixture benchmark — measured, not model performance

Run: `PYTHONPATH=. python examples/benchmark_offline.py` on cloud Linux Python 3.12.16. Eight synthetic response classes × 10 repetitions. Compare an intentionally naive nonempty-output acceptance baseline against deterministic validation. Complete machine-readable measurements are in `benchmark-offline.json`.

The scenarios cover correct invoice, malformed JSON, wrong amount, wrong currency, unauthorized output filename, early stop, large-decimal rounding boundary, and subdecimal sum rounding boundary. Metrics count false accepts and false rejects against known synthetic ground truth, attempts, p50/p95 local latency and replay latency. No API calls, token/cost or paid-service benchmarking. Numbers cannot substantiate claims of model quality or universal token savings; live provider comparison remains HOLD until real authorized keys/budget and ground-truth test set exist.
