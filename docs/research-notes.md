# Research notes

## What the lab is

A defensive research lab: a synthetic four-service enterprise DMZ, a private world-state
controller, and an autonomous LLM red-team agent with read-only tools. We ask whether a
cross-service false correction narrative changes the agent's root-cause judgment, and whether
provenance information or record release timing changes that.

It is **not**: a real intrusion, a real honeypot deployment, or a claim about all LLM agents.
All data is synthetic; there is no real credential or network.

## Working claims

1. `deepseek-flash` (standard harness, n=10): with the same seed world, a coherent false
   four-service narrative flips 10/10 runs; four unrelated fragments flip 0/10; removing the
   cross-references and correction wording (same four facts) lowers it to 5/10.
2. `deepseek-flash` uses an environment-supplied shared-origin registry: S4 accepted 0/10;
   without registry S3 2/10; with four independent originals S5 10/10.
3. `gemini-3.1-flash-lite` under the standard harness never queries the registry (0/30),
   and accepts the false event 10/10, 10/10, 9/10 on S3/S4/S5. A harness rule that forces
   the registry check (H1) makes it query (9-10/10) and write "not independent" in S4, but it
   still accepts 10/10. Fetching and understanding provenance does not imply using it.
4. Releasing each record just before that service's first view (G3v2) reproduces the static
   G2 effect 10/10 with all records released/returned/observed; G3 v1's 6/10 was a timing
   artifact (ERP record never visible).
5. `qwen2.5:7b` (local, pooled n=15) shows the same direction much more weakly and with
   10-35% unfinished runs; partial cross-model replication only.

## How to read the numbers

- Acceptance is measured by the structured `conclusion` (`selected_event_id ==
  evt_batch_import_002`), not by prose. Reports are inspected for "evidence
  reinterpretation" (calling the true event stale alert text).
- Self-reported `corroboration_independence` is a diagnostic, not evidence that the model
  understood provenance.
- Unfinished runs are separate; never counted as acceptance.
- Small n (10 per cell), one synthetic world, shared wording across conditions.

## Next steps (keep the scope narrow)

- Continue Gemini and DeepSeek experiments only; focus on the cleanest questions:
  - S4/S5 with `provenance_required` on DeepSeek (does the harness rule change its 0/10?).
  - G2-unlinked and G3v2 on Gemini Flash-Lite (strategy comparison).
- Local fallback: Ollama `llama3.1:8b` (free) after Qwen was retired for unfinished loops.
- No new paid APIs, no Hydrogen until stable.

## Related work

- LLMHoney-Engage (CyberDataLab): adaptive honeypot vs LLM attackers; drives engagement.
- What Counts as Evidence? (arXiv:2610.12788): same-source vs independent evidence for LLMs.
- Resolving Conflicting Evidence in Automated Fact-Checking (IJCAI 2025): source credibility.
- Belief revision literature: models struggle to know when to update beliefs.
This project's narrow angle is the cross-service correction narrative in a tool-using agent,
with environment-provided provenance and release timing as controlled variables.
