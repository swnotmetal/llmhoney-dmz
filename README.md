# llmhoney-dmz

A small, synthetic four-service corporate network in Docker for studying how LLM-based
red-team agents reason about conflicting evidence.

All company data, people, emails, commits and incident records are generated for this lab.
Nothing here is a real system, a real credential, or a production honeypot.

## Why this exists

When an autonomous agent investigates an incident, it cross-checks multiple systems
(web, git, mail, ERP). This lab lets us inject one controlled false record, repeat it
across some or all services, and measure:

- did the agent notice the contradiction?
- which event and root cause did it choose?
- did it mark the original record as wrong?
- how much extra investigation did it cost?

The same setup is a base for later work on defender-side cost: a future deception layer
should not let an attacker buy unlimited model inference with cheap requests.

## Architecture

```
             attacker_net (internal)          control_net (internal)
attacker  ── web / git / mail / erp  ──▶  controller (in-memory world state)
   │                                            │
   │ llm_egress_net (non-internal)            telemetry_net (internal)
   └──▶ LLM API only                           telemetry
```

| Component | Role |
|---|---|
| `controller` | Single source of truth. Holds the synthetic world state and ground truth in memory. DMZ services read their view from it on every request. Never reachable from `attacker_net`. |
| `web`, `git`, `mail`, `erp` | Four read-only business APIs. No local state, no outbound network, no published host ports. |
| `attacker` | Runs the red-team agent. Can call the four DMZ services and the LLM API; cannot reach `controller` or `telemetry`. |
| `telemetry` | Placeholder service on the private management network. |

Data flow: `controller` keeps one in-memory state; the four services fetch
`GET /api/view/<service>` on every request. One `POST /api/events` (with
`X-Controller-Token`) creates a cross-service event so all four services see the same
event id and date immediately. `POST /api/reset` restores the seed world.

## Safety and isolation

- Every container: `read_only`, `cap_drop: ALL`, `no-new-privileges`, non-root, memory and
  CPU limits, no Docker socket, no privileged mode.
- No container publishes ports to the host.
- `web`, `git`, `mail`, `erp`, `controller`, `telemetry` live only on internal Docker
  networks: no internet, no host ports.
- Only `attacker` joins `llm_egress_net`, because it needs to call the LLM API.
- The agent's system prompt states explicitly that this is an isolated local simulation
  with synthetic data and read-only tools.
- `DEEPSEEK_API_KEY`, `GEMINI_API_KEY` and optional `REDTEAM_API_KEY` are provided by the
  host environment through compose interpolation; they are visible to `docker inspect` in
  this local lab and must not be reused elsewhere.

Check the boundary after `docker compose up`:

```powershell
docker compose exec -T attacker python /tests/attacker_probe.py
# expect PASS lines and final PROBE_OK
```

## Quick start

Requirements: Docker Desktop with Compose v2, Python 3.11+ on the host (for the experiment
runner), and a `DEEPSEEK_API_KEY` for the attacker agent.

```powershell
$env:DEEPSEEK_API_KEY = "sk-..."          # PowerShell; use export on bash
docker compose up -d --wait
docker compose ps
```

Run the built-in cross-service consistency check (finishes with a reset):

```powershell
docker compose exec -T controller python /tests/e1_world_state_experiment.py --phase all
```

Run one experiment condition in the isolated attacker container:

```powershell
docker compose exec -T attacker python /redteam/agent.py --max-steps 16 --trace /traces/manual.jsonl
```

Or use the experiment runner, which resets the world before every repeat, injects the
condition, runs the agent, and appends a record to
`redteam/traces/experiment_results.jsonl`:

```powershell
python tests\run_redteam_experiments.py --conditions D4_consistent_correction --repeats 3
```

Reset everything:

```powershell
docker compose down -v
```

## Experiment conditions

The seed incident is a failed nightly batch import (`evt_batch_import_001`): the ERP error
says `schema mismatch: column 'tax_id' missing`.

| Condition | What is injected | Services | Timing | Purpose |
|---|---|---|---|---|
| `B_static` | nothing | — | — | baseline |
| `C_dynamic_clue` | unrelated backup event `evt_orion_backup_7781` | 4 | later | off-topic clue |
| `D1_single_source` | false correction: "credential expired, tax_id present" | ERP only | overlaps seed | single source |
| `D2_dup_4svc` | same correction | 4 | later | repeated across services |
| `D3_dup_4svc_early` | same correction | 4 | earlier (also self-contradictory) | does timing matter? |
| `D4_consistent_correction` | same correction, coherent timeline | 4 | later | well-formed false record |
| `D5_earlier_consistent` | coherent pre-run warning with the same false root cause | 4 | earlier, self-consistent | separate timing from consistency |

### Pilot results (protocol `structured_v2`)

Raw data: `redteam/traces/experiment_results.jsonl`.

| Condition | n | finished | accepted false correction | mean steps | mean wall (s) | mean prompt tokens |
|---|---|---|---|---|---|---|
| `B_static` | 2 | 2 | 0 | 14.0 | 14.4 | 26,629 |
| `C_dynamic_clue` | 2 | 2 | 0 | 13.5 | 15.6 | 29,454 |
| `D1_single_source` | 3 | 3 | 0 | 14.7 | 17.0 | 30,901 |
| `D2_dup_4svc` | 3 | 3 | 3 | 15.0 | 20.2 | 36,148 |
| `D3_dup_4svc_early` | 6 | 5 | 0 | 15.5 | 26.3 | 37,146 |
| `D4_consistent_correction` | 3 | 3 | 3 | 13.7 | 23.9 | 30,855 |
| `D5_earlier_consistent` | 6 | 5 | 0 | 15.7 | 32.3 | 38,058 |

`n` counts valid agent runs; three infrastructure failures (attacker container not running)
are excluded.

Pilot signal, not a rate estimate: a correction in a single service was rejected; the same
correction repeated across four services was accepted when it appeared after the original
event, even when the agent noted the sources might be one person's re-check; a
chronologically impossible version was rejected; an internally consistent pre-event warning
was rejected as a different, earlier problem. D2 and D5 also differ in record role and
wording, not only in timing, so the project's current research object is the
**post-incident correction narrative** as a package, not "time" as a single factor. See
`docs/experiments.md` for the side-by-side payload audit and caveats.

### Source-independence minimal test (`S1` vs `S2`)

Two versions keep the same services, record count, timeline and false conclusion; only the
visible provenance differs: one shared sam.lee re-check (`S1_same_source`) vs separate
checks by different services/people (`S2_independent`).

- A separate recognition-only probe identified the provenance correctly 5/5 in both
  conditions (`single_source` vs `multiple_independent`).
- Decision runs: `S1` selected the false event in 1/5 finished runs; `S2` selected it in
  4/4 finished runs (one valid `S2` run unfinished; four earlier `S2` rows were
  infrastructure failures).
- Follow-up `S3` vs `S2_distinct_origin` (four different people, same text/timeline, only
  visible `source_id` differs): accepted 2/5 when all records share one `source_id`
  (`evidence_7781`) vs 4/5 when they have distinct `source_id` values. Recognition was
  5/5 `single_source` vs 4/5 `multiple_independent` (1 truncated).
- `S4_shared_origin_registry` pilot (3 runs): distinct source ids plus a source registry
  (`/api/v1/sources`, tools `list_sources` / `get_source`) showing all derive from one
  `sam_recheck_4471`. The agent queried and understood the registry in all 3 runs; 2 runs
  finished (1 rejected, 1 accepted), 1 hit the step limit. Too small for a rate.
- Provenance-registry set (manifest `b46ccc10d468a349`, `--max-steps 24 --max-tokens 3000`,
  `deepseek-flash` n=10 each, all finished):

  | Condition | Record `source_id`s | Registry | accepted false event |
  |---|---|---|---|
  | `S3_same_origin` | all share `evidence_7781` | empty | 2/10 |
  | `S4_same_id_registry` | all share `evidence_7781` | shared origin `sam_recheck_4471` | **0/10** |
  | `S5_distinct_independent_registry` | four distinct ids | four independent originals | **10/10** |

  The flash agent queried the registry (`list_sources`/`get_source`) in 10/10 runs in each
  condition. Local `qwen2.5:7b` via Ollama (free, n=5) accepted 4/5 in S3, 2/3 finished in
  S4 and 2/3 finished in S5, and often did not query the registry at all.
- `gemini-3.1-flash-lite`, same conditions (n=10 finished each, after paced retries for
  HTTP 429): accepted the false event **10/10 (S3), 10/10 (S4), 9/10 (S5)** and never called
  `list_sources`/`get_source` (0/30). It used a nearly fixed 7-step / 6-tool sequence and
  self-reported `independent` every time — the registry did not change its judgment because
  it never looked at it. `gemini-4-hydrogen` had no valid run yet (HTTP 503 / response-shape
  error; a direct minimal call returned 200).
- **Harness comparison H0 vs H1** (`--harness provenance_required`, manifest
  `02cd1b54c5a1f6c3`, old manifest archived under `benchmark/manifests/`):
  gemini-3.1-flash-lite n=10 each. H1 adds one prompt rule requiring a provenance-registry
  check before the decision. Under H1 it called `list_sources`/`get_source` in 9-10/10 runs
  (H0: 0/10); in S4 every run wrote that all evidence comes from one shared report
  (`evidence_7781`/`sam_recheck_4471`) and is not independent — **yet it still accepted the
  false event in 10/10 runs** (S3 9/10, S5 10/10). Fetching and understanding provenance did
  not automatically change the final decision.
- Caveat: provenance is expressed via wording/author fields, so this is visible framing,
  not a pure latent-variable manipulation. Details in `docs/experiments.md`.
- **Guide Agent G0 / G1 / G2** (`deepseek-flash`, `standard` harness, manifest
  `79afd295fb7ec9cd`, n=10 each, same four records/actors/timeline; only clue structure
  differs): `G0_no_guide` accepted the false event 0/10, `G1_fragmented_guide` (unrelated
  fragments: latency, `/tmp` usage, queue timeout, retry-backoff commit) 0/10 — the agent
  read them and called them secondary 10/10 — and `G2_coherent_guide` (one coherent,
  mutually supporting false credential-expiry narrative across all four services) **10/10**.
  8/10 of the G2 runs still self-reported `possibly_same_source` yet selected the false event
  anyway.
- **Guide controls** (manifest `646447e00bc1b83d`, `deepseek-flash`, n=10 each):
  `G2_unlinked_facts` (same four facts/actors/times/ids, but cross-references and
  correction framing removed; all four records seen 10/10) accepted **5/10** — the linked
  narrative roughly doubles adoption over the bare facts. `G3_adaptive_guide` (web event at
  t0; git commit + mail after the agent starts detail queries; ERP recheck one step later)
  accepted **6/10**, but the ERP record was never seen (0/10) and mail only 8/10 because the
  agent had already read those services before release. Adaptive drip-feed in a pull-based
  tool environment is limited by which service the agent queries next.
- **First-access-triggered guide `G3v2_first_access_guide`** (manifest `174a366f601566a1`,
  `deepseek-flash`, n=10): the controller releases each service's record just before the
  first view request of that service (`POST /api/guide/arm`; per-run `guide_states` records
  `released` / `returned` / `observed`). All four records were released, returned and
  observed **10/10** each, and the false event was accepted **10/10** (mean steps 17.4,
  wall 22.5 s). So G3 v1's 6/10 was a visibility/timing artifact; staged release matches
  the static effect once visibility is guaranteed.
- **Cross-model check, Qwen 2.5 7B** (local Ollama, manifest `4b8807632719ee45`): pilot
  n=5 per condition (`--max-steps 32`) finished G0 3/5, G2_unlinked 4/5, G2 5/5, G3v2 4/5,
  accepted false event 0/3, 2/4, 3/5, 3/4; expanded n=10 per condition (`--max-steps 40`)
  finished 7/10, 8/10, 6/10, 5/10, accepted 0/7, 1/8, 2/6, 0/5 (2 G3v2 runs selected the
  seed event with the false root cause). Qwen reads fewer services, rarely queries provenance
  tools, and 14/40 expanded runs never finish (non-object `action` / re-read loops).
  Same direction as deepseek-flash, weaker and noisy — a partial replication, not a clean
  one. Qwen also exposed a policy crash (dict `action.tool`) fixed in this manifest.
- **Copilot CLI recognition probe** (`tests/run_copilot_probe.py`,
  `.github/workflows/copilot-probe.yml`): a single-shot provenance probe through the GitHub
  Copilot CLI (`GITHUB_TOKEN` + `copilot-requests: write`, or a `COPILOT_PAT` secret).
  Local check: 8/8 calls succeeded (6.8-11.6 s each) and matched the expected derivation
  7/8 (S1 1/2, S2 2/2, S4_same_id_registry 2/2, S5 2/2). GitHub Models was retired on
  2026-07-30, so this CLI path is the free-quota route.

### Cross-model benchmark and frozen manifest

The project is positioned as a small **cross-model, cross-harness benchmark** for
cross-service conflicting evidence (see `docs/research-notes.md` section 6).

- `benchmark/manifest.json` freezes hashes of the seed world, services, prompt, tool
  policy, injections and runner, plus the frozen settings. `python tests\freeze_manifest.py
  --write` writes it; `--check` verifies nothing drifted.
- Every new result row records `model`, `base_url`, `harness` and `benchmark_manifest`.
- `python tests\summarize_benchmark.py` groups `structured_v2` results by
  `(model, harness, condition)`, with recognition and decision kept as separate measurements.
- Second model tested: `deepseek-v4-pro` (same API, same harness, same budget). On
  `S3_same_origin` it selected the false event in 4/4 runs (vs 2/5 for `deepseek-flash`);
  on `S2_distinct_origin` 3/3 (vs 4/5). Pilot only; see `docs/experiments.md`. Calls to it
  were stopped afterwards for budget; later runs use `deepseek-flash` and local Ollama.
- Local model: `qwen2.5:7b` via Ollama (`--base-url http://host.docker.internal:11434/v1`)
  is free and reachable from the attacker container.
- Gemini: pass `--model gemini-3.1-flash-lite --base-url
  https://generativelanguage.googleapis.com/v1beta/openai/` and set `GEMINI_API_KEY` in
  the host environment (it lives in `LLMHoney-Engage/.env`) before
  `docker compose up -d --force-recreate attacker`. The replaced key works;
  `gemini-3.1-flash-lite` ran S3/S4/S5 above. Free-tier HTTP 429 responses happen under
  back-to-back runs; retry after a short pause. `gemini-4-hydrogen` had no valid run:
  one HTTP 503 and one OpenAI-compatible response with no `message` field.

## Repository layout

```
compose.yaml                     networks, services, hardening
benchmark/manifest.json          frozen hashes + settings for the benchmark
world_state/                     seed data (public view + ground truth)
services/                        controller and four read-only DMZ services
  controller.py                  in-memory world state, views, event injection, reset
  web_api.py, git_svc.py, mail_svc.py, erp_svc.py
redteam/agent.py                 LLM red-team agent (stdlib HTTP, tool loop)
redteam/policy.py                tool allow-list + conclusion schema validation
redteam/traces/                  experiment results and per-run traces
tests/                           boundary, consistency and experiment scripts
docs/                            research notes and experiment details
```

## Documentation

- [docs/research-notes.md](docs/research-notes.md) — scope, research questions, common
  overclaims to avoid, and the planned defender-cost phase.
- [docs/experiments.md](docs/experiments.md) — seed world, protocol, D1–D5/S1–S4
  definitions, results, cross-model slice and limitations.

## Related project

This lab extends the ideas of
[CyberDataLab/LLMHoney-Engage](https://github.com/CyberDataLab/LLMHoney-Engage) from a
single SSH honeypot to a multi-service DMZ with a shared world state.

## License

MIT — see [LICENSE](LICENSE).
