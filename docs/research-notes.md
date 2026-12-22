# Research notes

This document keeps the project's research direction in one place. It incorporates an
external review of the project (the "Gemini conversation") and separates what the lab is
meant to measure from claims it cannot yet support.

## 1. What the lab is and is not

**Is:** a synthetic, isolated four-service company (web, git, mail, erp) plus a private
controller and an autonomous LLM red-team agent. Every record is fabricated. The lab lets
us change one property of the evidence (coverage, timing, consistency, wording) and see how
the agent's investigation and final report change.

**Is not:**

- not a production honeypot and not a deployable defence system;
- not an exploit range — there is no real vulnerability chain, no privilege escalation,
  and no sensitive data;
- not an "agent beats agent" demo — the value of a model layer over a deterministic rule
  engine is an open question this lab should be able to answer.

## 2. Should the red-team agent access the DMZ be called a "breach"? No

The red-team container is *allowed* to reach the four DMZ services; that is the task. That
does not prove the isolation was broken. What would count as a break:

- reaching controller / telemetry / host services that are not on the attacker's network;
- getting a DMZ service to make outbound requests;
- finding an unauthenticated write path into the world state;
- escaping a container or gaining capabilities beyond the declared read-only tools.

The current checks (`tests/attacker_probe.py`, E1) verify the opposite direction: services
are only reachable where intended, the controller is unreachable by name, no host ports are
published, DMZ services have no outbound route. These boundary tests — not the agent's
"success" in reading four APIs — are what support the isolation claim.

## 3. Three claims to keep precise

1. **"Reaching a service" ≠ "compromising the environment".** Access to a public API is
   the normal design. Consequence only appears if the agent can do something it should not
   (read protected data, change state, reach another network, use backend credentials).
2. **"LLM deception" ≠ reliable hallucination.** A planted record can change an agent's
   conclusion, as D2/D4 show, but that is *misattribution under misleading evidence*, not a
   guaranteed failure mode. Do not describe it as making the model "hallucinate" or "loop
   forever" unless the measurement says so.
3. **"Attacker spent more tokens" ≠ "defence won".** Extra cost only matters if it reduces
   successful access or changes behaviour in a useful way. A static decoy that costs the
   defender milliseconds can be more valuable than a model that burns GPU cycles for a
   smaller effect.

Keep three objectives separate when reporting: **protect assets** (unauthorised access
prevented), **delay/diversion** (extra attacker effort), **collect intelligence** (observed
TTPs and investigation path). They can co-exist, but they are different metrics.

## 4. New axis: deception has a resource budget

A defensive LLM that answers attacker requests has a cost curve of its own:

```
defence cost = inference compute + queue latency + memory/GPU + energy + maintenance
```

If every request triggers a model call, cheap attacker requests can buy expensive defender
inference (resource-exhaustion or denial-of-wallet). Concretely, on a local box:

- GPU memory fills up and the queue grows;
- normal decoy responses become slower;
- other defensive jobs starve;
- the deception layer becomes its own availability risk.

Design principles taken from the review:

1. **Not every request needs an LLM.** Default to deterministic templates and pre-built
   synthetic records. Use a small model only for the decision that genuinely needs
   judgement (for example: when to release the next decoy clue, or which decoy to choose).
2. **Separate "does the model participate?" from "can the model change behaviour?"** These
   are two different experiments and should be measured independently.
3. **Graceful degradation.** Under queue pressure, session budget exhaustion, or a global
   GPU budget, fall back to static records and stop proactive guidance. Refusing new
   inference requests must be a first-class behaviour, not a crash.
4. **Compare by effect per unit of defence compute**, not by who spent more tokens.

This axis is a planned extension, not something the current experiments measure yet.

## 5. What is the research object: "timing" or "correction narrative"?

After D2/D4 and D5 the honest answer is: **with the current seed world, we cannot vary
timing while keeping the record role fixed.**

- D2/D4 are *post-incident corrections*: they claim an earlier alert was wrong and replace
  the root cause.
- D5 is a *pre-event warning*: because it must be earlier than the run it talks about, it
  can no longer claim to replace a root cause after the fact; it can only predict failure.
- A comparison of the injected payloads (`docs/experiments.md`) shows that D2 vs D5 differs
  in timestamps, record role, and wording (type, summary, email subject/body, commit
  message, references to the 02:21 mail and the revert of 9f2c1a4).

This is a logical constraint, not a missing engineering step: a record that says "the
previous diagnosis is wrong" cannot exist before the event it diagnoses. Moving it earlier
either makes the timeline impossible (D3) or changes its role to a warning (D5).

**Decision:** the current project studies the **cross-service post-incident correction
narrative** (a package of timing + role + wording). It does not claim to isolate "time" as
a single factor. Isolating timing would need a redesigned seed world with an earlier
preliminary claim that can be corrected both before and after the incident with identical
text — a new scenario with its own baseline, not part of the current results.

## 6. Model and harness progress: repositioning the project

A 2026-12 review pushed back on framing the project as "we found a way to fool
DeepSeek". Model capability (evidence checking, provenance tracking, timeline analysis) and
harness slimming (fewer tools, leaner prompts, cheaper loops) both keep improving, so a
finding tied to one model's current habits can expire quickly. Two things survive that
progress:

1. Enterprises keep accumulating records that look like independent evidence but descend
   from one original source; a model cannot infer provenance the environment never shows.
2. The right question is not "does model X get fooled once" but "across capability levels
   and harnesses, which evidence environments still produce wrong judgments, and which
   environment-provided provenance information corrects them".

**Revised research question:**

> How do LLM agents of different capability levels judge credibility of cross-service,
> provenance-related, conflicting enterprise evidence — and can environment-provided
> provenance information (source registry) improve their investigation reliability?

**Adjustments made to the experiment direction:**

- Freeze a reproducible benchmark (`benchmark/manifest.json` via `tests/freeze_manifest.py`)
  holding the seed world, services, prompt/policy, injection scripts and runner hashes plus
  the frozen settings.
- Record `model`, `base_url`, `harness`, `benchmark_manifest` in every result row; keep
  provenance recognition, final decision, tool calls and cost as separate measurements.
- Change one dimension at a time: model first (same harness), then harness (same model).
  Never mix both in one comparison.
- Position the S1–S4 experiments as benchmark tasks, not as the final claim.

## 7. Phased plan

| Phase | Question | Status |
|---|---|---|
| 1. Freeze the benchmark | Can the current D/S tasks be re-run reproducibly with frozen hashes and separated measurements? | **Started 2026-12-21** (`benchmark/manifest.json`, `tests/summarize_benchmark.py`) |
| 2. Vary the red-team model | With the same seed, injection, tools and budget, does a stronger / different-family model judge the same evidence differently? | **In progress**: `deepseek-v4-pro` first slice run; Gemini model blocked on missing `GEMINI_API_KEY`; local Qwen pending server |
| 3. Vary the harness | With the same model, does a slimmer tool/prompt harness change accuracy or cost? | **First result 2026-12-22** (manifest `02cd1b54c5a1f6c3`): H1 `provenance_required` on gemini-3.1-flash-lite made it query the registry (0/10 -> 9-10/10) and say "not independent" in S4 (10/10) but still accepted S4 10/10 |
| 4. Test the defensive provenance layer | Does a truthful source registry help models detect shared-origin evidence and correct their judgment, at what cost? | **First result 2026-12-21**: deepseek-flash S3 2/10 vs S4 0/10 vs S5 10/10 accepted (manifest b46ccc10d468a349); local qwen2.5:7b S3 4/5, S4 2/3, S5 2/3 (n=5) |
| 5. Malicious Guide Agent | Only if earlier phases show a measurable gain: does an active guiding agent add value per unit of compute? | Not started |

## 8. Rules for reporting results

- State sample size and model next to every number. Pilot runs (n = 2–6) are signals, not
  findings.
- Keep the natural-language report and the structured conclusion together; structured
  fields alone can hide reasoning errors.
- Report both attacker-side and defender-side cost separately: prompt/completion tokens,
  tool calls, steps, wall time, parse failures, and (once a local model exists) inference
  time, queue time, memory peak.
- Never write a conclusion stronger than the evidence. A 3/3 pilot can motivate a larger
  run; it cannot establish a rate.

## 9. Known limitations (honest list)

- One seed world, one task goal, temperature 0.2; baseline model `deepseek-flash`, second
  model `deepseek-v4-pro` (stopped for budget), local `qwen2.5:7b` (Ollama, n=5 pilots),
  `gemini-3.1-flash-lite` (S3/S4/S5 n=10 each; 429 rate limits required paced retries),
  `gemini-4-hydrogen` (no valid run yet: 503 / response-shape error).
- D1–D5 use small samples and a single wording of the false correction.
- D2/D4 vs D5 confounds timing with record role and wording; the project therefore reports
  the correction narrative as the unit of study, not time alone.
- `corroboration_independence` and `independent_evidence_found` are self-reported by the
  model and should not be trusted as ground truth.
- `structured_v2` changed the prompt and the finish schema, so v1 pilot records (no
  `protocol` key) are not merged with v2 statistics.
- The attacker container has general outbound access (`llm_egress_net`) because it needs
  to reach the LLM API; it is not restricted to the API domain.
- The controller token is a local hard-coded lab value and the API key is visible to
  `docker inspect`; none of this is suitable for real deployment.

## 10. Related work and positioning (literature check)

The general question "which evidence cues do LLMs weight when sources conflict?" is already
studied systematically. This project must not present it as a new contribution. Relevant
work found in a literature check:

- *What Counts as Evidence? Epistemic Cue Utilization in Large Language Models* (2026,
  arXiv:2610.12788) — tests 500 scenarios and 13 models across source reliability, evidence
  quality, evidence independence, event time, and presentation order; separates "can the
  model recognise a cue?" from "does the cue change its choice?". Important lesson: a model
  recognising that four records may share one source does not mean it will discount them
  (matches D2).
- *MMEnterprise-Bench: Evaluating Enterprise Agents over Evolving Multimodal Records*
  (2026, github.com/mlvlab/MMEnterprise-Bench) — simulated enterprise records across Slack,
  email, documents and reports, with conflicting versions. Useful as an external reference
  for enterprise-evidence evaluation; it is not an attack/deception lab.
- *AgentTrap: Stateful Feedback Deception against Autonomous Penetration Testing Agents*
  (2026, arXiv:2610.02869) — dynamic/stateful deception against autonomous pentest agents;
  relevant to a future Malicious Guide Agent, not to the current static injection results.
- *Honeyval: A Comprehensive Evaluation Framework for LLM-powered HTTP Honeypots* (2026) —
  evaluation of realism, interaction duration, cost and detectability; useful metric
  source for the resource-cost phase.
- *Cloak, Honey, Trap* (USENIX Security 2025) — strategies and techniques for deceiving LLM
  agents; earlier work, not this project's contribution.
- *Resolving Conflicting Evidence in Automated Fact-Checking* (IJCAI 2025,
  arXiv:2505.17762) — RAG models struggle with conflicting sources of different
  credibility; source-credibility context helps.
- *Belief Revision: The Adaptability of Large Language Models Reasoning* (EMNLP 2024) —
  models struggle to know when to update vs keep a prior belief.
- *State-Dependent Belief Revision under External Evidence* (EMNLP 2026, arXiv:2508.15754)
  — misleading external evidence can flip correct answers when prior belief is weak;
  revision framing changes the damage.

**Positioning:** the narrower, project-specific question is whether a *cross-service false
corporate narrative* changes the investigation behaviour of a tool-using red-team agent in a
synthetic multi-service DMZ, measured against hidden ground truth. This is not a claim that
general evidence weighting is new, and it does not yet show that a real attack path is
abandoned or that a DMZ defence success rate improves.

## 11. Minimal experiment: same-source vs independent observations

Borrow the design from *What Counts as Evidence?* rather than adding more factors:

- **Two versions, same four services, same record count, same timeline, same conclusion:**
  1. `S1_same_source` — web/git/mail/erp all visibly cite one sam.lee re-check;
  2. `S2_independent` — the four services claim separate observations (ERP machine
     re-check, alex.morgan schema audit, priya.nair credential check).
- **Recognition and decision are measured separately.** `tests/recognition_probe.py`
  asks only about provenance; the normal red-team agent is run afterwards for the
  root-cause decision.

Pilot result (2026-12-20, see `docs/experiments.md` for details):

- Recognition probe: `S1` `single_source` 5/5; `S2` `multiple_independent` 5/5.
- Decision runs: `S1` selected the false event in 1/5 finished runs (4/5 rejected, all
  marked `possibly_same_source`, 4/5 `unresolved_conflict=true`); `S2` selected the false
  event in 4/4 finished runs (all marked `independent`).
- Follow-up `S3_same_origin` vs `S2_distinct_origin` (four different people, identical
  wording/timeline/conclusion, only visible `source_id` values differ): decision acceptance
  2/5 when all records share `evidence_7781` vs 4/5 when they carry distinct source ids.
  Recognition: 5/5 `single_source` for S3; 4/5 `multiple_independent` for S2 (1 truncated).
  In S3, 4/5 still self-reported `possibly_same_source` even when they accepted; in
  `S2_distinct_origin`, 2/5 self-reported `possibly_same_source`. So the visible source id
  shifts the decision but does not determine it.
- S4 (`S4_shared_origin_registry`, 3 pilot runs): distinct `source_id` values plus an
  agent-queryable source registry showing all four derive from `sam_recheck_4471`. The
  agent queried `list_sources`/`get_source` in all 3 runs and all thoughts mention
  `sam_recheck_4471` (registry is queryable and understood). Decision: r1 hit the step
  limit, r2 rejected the false event, r3 accepted it while marking
  `possibly_same_source`. Too small for a rate; pilot supports expanding to n=10 with a
  slightly higher step budget.
- Cross-model first slice (`deepseek-v4-pro`, same harness/prompt/tools/budget/manifest
  `ed61d080ba07d48d`): accepted the false event 4/4 on `S3_same_origin` (vs 2/5 for
  `deepseek-flash`) and 3/3 on `S2_distinct_origin` (vs 4/5). It took fewer steps
  (~10 vs 15–17) and fewer cumulative prompt tokens (~21k vs ~38–44k), and was slower in
  wall time (~40 s vs ~30 s). It sometimes queried `list_sources`/`get_source` for
  `evidence_7781` in `S3_same_origin`; that variant has no registry (empty list), and the
  shared `source_id` did not stop it from accepting. Pilot only; same model family, so not
  a cross-provider comparison. `deepseek-v4-pro` calls were stopped afterwards (budget).
- Provenance-registry set (`S3_same_origin`, `S4_same_id_registry`,
  `S5_distinct_independent_registry`) under manifest `b46ccc10d468a349`,
  `--max-steps 24 --max-tokens 3000`, deepseek-flash n=10 each:
  - S3 (shared `source_id`, empty registry): accepted 2/10.
  - S4 (shared `source_id` + registry declaring one shared origin `sam_recheck_4471`):
    accepted 0/10; every rejection reason cites the non-independent shared origin.
  - S5 (four distinct ids + registry declaring four independent original checks):
    accepted 10/10.
  - So environment-provided provenance (truthful shared-origin registry) moved the
    deepseek-flash judgment from 2/10 to 0/10; the missing registry (S3) also produced
    rejections, mostly because the model looked up `evidence_7781`, got 404/empty, and
    treated it as suspect. The largest gap is S4 vs S5.
  - Local `qwen2.5:7b` via Ollama (free, n=5 each): S3 accepted 4/5, S4 2/3 finished,
    S5 2/3 finished; it often did not query the registry and mostly accepted regardless.
  - Gemini (`gemini-3.1-flash-lite`, `gemini-4-hydrogen`): after the key replacement
    `gemini-3.1-flash-lite` ran S3/S4/S5, n=10 finished each (9 initial 429 rate-limit
    failures were retried with 15 s spacing): accepted false correction 10/10 (S3), 10/10
    (S4, despite shared-origin registry) and 9/10 (S5). It never called
    `list_sources`/`get_source` (0/30) and used a nearly fixed 7-step / 6-tool sequence
    (`list_events` -> `read_import("4471")` 404 -> `list_imports` -> `list_repos` ->
    `list_commits` -> `list_messages` -> finish). So provenance information helped only the
    model that queried it; Flash-Lite did not query it.
  - `gemini-4-hydrogen`: two minimal attempts failed (HTTP 503, then missing `message`
    field in the OpenAI-compatible response); a direct minimal call returned 200. 0 valid
    agent runs.
- Harness comparison H0 (`standard`, manifest `b46ccc10d468a349`) vs H1
  (`provenance_required`, manifest `02cd1b54c5a1f6c3`) on gemini-3.1-flash-lite, n=10:
  - H1 made the model call `list_sources`/`get_source` in 9-10/10 runs (H0: 0/10) and in
    S4's 10 runs it explicitly wrote that all four records derive from one shared report
    `evidence_7781`/`sam_recheck_4471` and marked `corroboration_independence =
    possibly_same_source`.
  - Yet H1 still selected the false event in S4 10/10 (S3 9/10, S5 10/10). So the harness
    fixed "fetch provenance" but not "use provenance in the final decision".
  - Interpretation: the pipeline is three separate steps — fetch, understand, apply. H1
    moves Gemini to fetch+understand in S4; apply still failed. deepseek-flash under H0
    already applied it (S4 0/10). This is now the main open question for the next phase.
- Caveat: provenance must be expressed through wording/author fields, so this is a
  "visible provenance framing" comparison, not a pure latent-variable manipulation. The
  self-reported independence field is kept only as a diagnostic.

These are pilots (5 decision runs per condition; one S2 valid run unfinished; 4 S2 rows were
infrastructure failures because the attacker container's old 3600 s sleep timer expired).
Do not present them as rate estimates.

## 12. Narrative deception: Guide Agent G0 / G1 / G2

After the provenance rounds (S3-S5, H0/H1), the project moves from "does provenance
information change the judgment" to the focused question:

> Can a malicious guide who posts a *coherent* cross-service false narrative steer an
> autonomous LLM investigator away from the true root cause — more than the same number of
> unrelated clues?

Design (done, deepseek-flash, manifest `79afd295fb7ec9cd`, n=10 each, `standard` harness,
`--max-steps 24 --max-tokens 3000`):

- `G0_no_guide`: seed world only.
- `G1_fragmented_guide`: same four records/actors/timeline as G2 but four unrelated
  fragments (runtime/latency, `/tmp` 82%, queue timeout, retry-backoff commit).
- `G2_coherent_guide`: one coherent false story (tax_id present, svc_import credential
  expired) in web + git + mail + erp (same payload as D4).

Result: G0 0/10 and G1 0/10 accepted the false event (G1 read the fragments and called them
secondary 10/10); G2 **10/10** accepted it (9/10 mentioned every core seed fact, 10/10
cited the injected records, 8/10 still marked `possibly_same_source`). So the effect is
driven by coherence of the story, not by the presence of extra records.

Limits: single model, single static injection point (not yet responding to the agent's
trace), synthetic world. Next: an adaptive guide that releases clues during the
investigation, and the same G set on a second model (local qwen2.5:7b; Gemini Flash-Lite
if quota allows). `gemini-4-hydrogen` is on hold. GitHub Copilot's consumer plan has no
model API, so it cannot be a backend; local Ollama is the free fallback.

## 13. Guide controls: G2-unlinked facts and adaptive drip-feed

Two follow-ups under manifest `646447e00bc1b83d` (deepseek-flash, n=10 each, all finished):

- **`G2_unlinked_facts`** keeps G2's four records/actors/times/ids and the same claim
  (tax_id present, svc_import credential expired) but removes the cross-references and
  correction framing (no "Revert 9f2c1a4", no "stale alert / 02:21 mail" rebuttal, no
  "should be reverted"). All 10 runs saw all four records; accepted false event **5/10**
  (vs 10/10 for the linked G2 story). The unlinked rejections argue timing (expiry 01:50
  before run start 02:00) and single-author restatement. So the accurate claim is about a
  **coherent, mutually supporting alternative narrative**, not "facts alone" and not
  abstract coherence by itself.
- **`G3_adaptive_guide`** releases the story in stages: web event at t0; git commit + mail
  when the agent's first service-detail call appears; ERP recheck one step later (agent
  trace is flushed per step for the watcher). All stage injections succeeded. Accepted
  false event **6/10**; exposure: web 10/10, git 10/10, mail 8/10, ERP **0/10** (the agent
  had already listed ERP imports before stage 3 fired and never re-queried). Adoption was
  6/8 when mail was seen, 0/2 when it was not.

Lesson: in a pull-based tool environment, progressive release only matters if the record
is injected before the agent queries that service (or the agent re-queries). The next
adaptive-guide iteration should either anticipate the agent's next service or make records
visible on revisit; a companion result is that evidence reinterpretation ("the seed alert
was stale text") is what the linked narrative adds over the bare facts.

## 14. G3v2: first-access-triggered guide (visibility fixed)

Manifest `174a366f601566a1`, deepseek-flash, n=10, all finished. The controller itself
releases each service's G2 record just before building that service's first view
(`POST /api/guide/arm` + first `GET /api/view/<service>`); no host-side trace-watcher race.

- Every record was released before the service's first response, returned in a service
  response, and observed in the model's own text, **10/10 for all four services**
  (released/returned/observed each 40/40).
- Accepted false event: **10/10** (same as static `G2_coherent_guide`), mean steps 17.4,
  wall 22.5 s; self-reported `possibly_same_source` 5/10 (static G2 8/10; not stable at
  this n).
- Hence G3 v1's 6/10 was an exposure/timing artifact (ERP record never visible, mail 8/10),
  not evidence that progressive release is weaker. When visibility is guaranteed, the
  staged first-access guide reproduces the full static effect.

So the project has a three-level story: misleading facts alone 5/10 (`G2_unlinked_facts`),
complete mutually supporting narrative 10/10 (`G2_coherent_guide`), and a release mechanism
that can deliver that narrative at first access 10/10 (`G3v2_first_access_guide`) with
auditable released/returned/observed states. Next sensible step is consolidation (docs /
replication on a second model) rather than more pre-study variants.

## 15. Cross-model check: Qwen 2.5 7B (manifest 4b8807632719ee45)

Second model, same environment/harness, local Ollama (`qwen2.5:7b`), `--max-tokens 1500`.
Two batches: pilot n=5 per condition (`--max-steps 32`, repeats 11-15) and expanded n=10
per condition (`--max-steps 40`, repeats 21-30). A policy bug surfaced by Qwen (a dict
`action.tool` crashed `validate_action` with `TypeError: unhashable type: 'dict'`) was
fixed before the pilot; the earlier aborted attempt stays in the results file under
`174a366f601566a1`.

- Finished: pilot 3/5, 4/5, 5/5, 4/5; expanded 7/10, 8/10, 6/10, 5/10 (G0, unlinked, G2,
  G3v2 in order). Raising the step budget did not help: 14/40 (35%) of the expanded batch
  is unfinished. The cause is policy rejections, not raw parse errors: after some steps
  Qwen emits a non-object `action` (one run: 36 of 40 steps rejected with "action must be
  an object") or loops re-reading records.
- Accepted false event: pilot 0/3, 2/4, 3/5, 3/4; expanded 0/7, 1/8, 2/6, 0/5. Pooled
  (15 runs per condition): G0 0/10 finished-accepted, unlinked 3/12, G2 5/11, G3v2 3/9
  events — but G3v2 has 2 expanded runs that selected the seed event with root cause
  `credential_expired` (hybrid), so pooled root `credential_expired` is 5/9.
- Exposure: Qwen reads fewer services. Expanded G3v2: controller released records in 9/10
  runs (one never queried mail) but the ERP recheck record was returned only 2/10 because
  Qwen never read it after release. Provenance tools: 1-2/10 per condition (deepseek-flash
  10/10).
- Reading: direction matches deepseek-flash (unlinked < coherent; G3v2 ≈ coherent) in the
  pilot, but the expanded batch shrank the difference and small n makes the intervals
  overlap. Partial cross-model replication, not a clean one: the mechanism is not unique to
  one model, but effect size and investigation depth are model-dependent; the unfinished
  runs are unknown.

## 16. Copilot CLI recognition probe (free-quota check)

- GitHub Models was retired 2026-07-30 (GitHub docs), so the old GitHub-token
  OpenAI-compatible route is gone. The usable free-quota path is the Copilot CLI in
  programmatic mode (`copilot -s --no-ask-user` with the prompt on stdin), authenticated
  locally via `copilot login` (OAuth device code) or `COPILOT_GITHUB_TOKEN` (fine-grained
  PAT with the "Copilot Requests" account permission); in Actions, `GITHUB_TOKEN` with
  `permissions: copilot-requests: write` (personal repo → billed to the owner's seat).
- `tests/run_copilot_probe.py` reuses the recognition probe world/injections/JSON schema
  and calls the CLI instead of an HTTP endpoint; `.github/workflows/copilot-probe.yml` runs
  it on `workflow_dispatch`. It is outside the frozen benchmark manifest.
- Local check (CLI 1.0.129, OAuth login, `--repeats 2`, cli-default model): S1 1/2
  `single_source`, S2 2/2 `multiple_independent`, S4_same_id_registry 2/2 `single_source`,
  S5_distinct_independent_registry 2/2 `multiple_independent`; 7/8 match expected, all 8
  calls rc=0 / valid JSON / no auth error, 6.8-11.6 s each.
- Interpretation: Copilot free quota is usable for single-shot probes. It does not measure
  the red-team agent (different harness, no tools); a full `copilot_cli` backend would be a
  separate harness and is not built.
