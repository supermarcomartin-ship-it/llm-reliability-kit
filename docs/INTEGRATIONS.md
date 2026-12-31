# Integrate without coupling to a model provider
The library is a deterministic verifier and state harness. A trusted developer adapter is the only place to integrate a model SDK. The adapter must control provider authorization, network destinations, quota and timeout, and return UTF-8 proposed outputs. Never let a model choose an executable or module path.

Useful first integrations:
1. Batch document extraction: pin the source bytes, declare exact required JSON fields and source equality/sum rules, use accepted-artifact receipts for downstream import.
2. CI artifact checks: choose a plan containing immutable required outputs, return only provider proposals, fail on mismatch or blocked dependencies; independent nondependent checks continue.
3. Agent workflow adapters: route one current task at a time and preserve accepted artifacts across transient failure. Adapter integration must be independently tested; this release does not bundle live OpenAI, Anthropic, Gemini or Ollama support.

The examples in the repository are fully executable offline; adopt them first before adding any network integration.
