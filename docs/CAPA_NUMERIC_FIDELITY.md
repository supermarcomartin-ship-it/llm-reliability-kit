# CAPA: exact numeric integrity — v0.1.1

**Detection:** independent review identified false acceptance when a source decimal JSON literal 9007199254740993.0 is compared with incorrect 9007199254740992.0, and when an exact source sum 0.10000000000000001 is compared with incorrect 0.1.

**Root cause:** v0.1.0 strict JSON parse used binary float, rounding distinct mathematical values to identical in-memory numbers before canonical equality and sums. Converting already-rounded float to Decimal could not recover digits. Browser JSON.parse could likewise round an editable numeric enum before reaching server.

**Correction:** strict JSON parse now consumes decimal lexemes directly into bounded Decimal. Lossless canonical JSON emits exact digits with equivalent integer/decimal forms normalized together; booleans remain distinct. Sum uses exact Fraction from bounded Decimal (float prohibited). Nonfinite, unsupported range and binary float Python API values fail closed. GUI sends raw plan, input and fixture editor strings; server parses exact. Timing-only measured floats are explicitly converted to decimal strings for audit metrics, not used in source validation. Verifier version binds checkpoint and receipt; v0.1.0 prior PASS must not resume. Existing old archive remains superseded historical evidence.

**Prevention evidence:** targeted suite in tests/test_numeric_fidelity.py showed 8 failures / 11 on pre-fix v0.1.0, including both independently reported false-PASS boundaries; final v0.1.1 targeted 11/11 passed, GUI raw editor exact enum case added; complete final test-output.txt. Rebuilt versioned package, verified portable entrypoints, expanded synthetic benchmark to include both precision boundaries. No live provider calls, no public release.

**Residual:** direct trusted adapter code must avoid prior binary-float coercion before returning UTF-8 JSON strings. Limits described in ARCHITECTURE.md. Independent review of the exact prior v0.1.1 artifact confirmed the affected numeric correction and artifact parity. The public packaging metadata is separate; this is not an independent security certification.
