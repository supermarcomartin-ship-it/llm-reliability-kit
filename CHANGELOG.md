# 0.1.1 candidate
- Release-critical numeric integrity CAPA: exact bounded Decimal parse and canonicalization, rational sums, no binary float coercion, exact numeric enum and equality, raw GUI JSON editors.
- Verifier version binds every checkpoint/receipt; earlier v0.1.0 PASS cannot be trusted by this version, fresh run required.
- Red→green independent-review regressions and portable package rebuilt.

# 0.1.0 candidate
- Versioned task graph, source SHA-256, deterministic JSON/schema and source checks.
- Bounded retry, fail-skip/blocked dependencies, checkpoint/resume, durable receipts, exact replay.
- Offline fixture worker, three demos, local loopback UI.
- Portable Python package; no live provider support claimed.
