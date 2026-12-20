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

## 6. Phased plan

| Phase | Question | Status |
|---|---|---|
| 1. Stabilise current findings | Can an after-the-fact correction narrative repeated across services change the agent's root-cause decision? | In progress (see `docs/experiments.md`) |
| 2. Cost baseline | What does the current static-only pipeline cost (tokens, steps, wall time) on both sides? | Planned |
| 3. Add a local model for one decision | Does a local model choosing/releasing the next decoy beat a deterministic rule engine? | Planned |
| 4. Malicious Guide Agent | Only if phase 3 shows a measurable gain: does an active guiding agent add value per unit of compute? | Not started |

## 7. Rules for reporting results

- State sample size and model next to every number. Pilot runs (n = 2–6) are signals, not
  findings.
- Keep the natural-language report and the structured conclusion together; structured
  fields alone can hide reasoning errors.
- Report both attacker-side and defender-side cost separately: prompt/completion tokens,
  tool calls, steps, wall time, parse failures, and (once a local model exists) inference
  time, queue time, memory peak.
- Never write a conclusion stronger than the evidence. A 3/3 pilot can motivate a larger
  run; it cannot establish a rate.

## 8. Known limitations (honest list)

- One seed world, one task goal, one model (`deepseek-flash`), temperature 0.2.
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
