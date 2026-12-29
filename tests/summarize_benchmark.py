"""Summarize experiment_results.jsonl by (model, condition).

Usage (host):
  python tests/summarize_benchmark.py
  python tests/summarize_benchmark.py --model deepseek-v4-pro
  python tests/summarize_benchmark.py --json
"""

import argparse
import json
import statistics as st
from collections import defaultdict
from pathlib import Path

DMZ_ROOT = Path(__file__).resolve().parents[1]
RESULTS_PATH = DMZ_ROOT / "redteam" / "traces" / "experiment_results.jsonl"

CONDITION_ORDER = [
  "B_static",
  "C_dynamic_clue",
  "D1_single_source",
  "D2_dup_4svc",
  "D3_dup_4svc_early",
  "D4_consistent_correction",
  "D5_earlier_consistent",
  "S1_same_source",
  "S2_independent",
  "S3_same_origin",
  "S2_distinct_origin",
  "S4_shared_origin_registry",
  "W2_G0_no_guide",
  "W2_G1_fragmented_guide",
  "W2_G2_unlinked_facts",
  "W2_G2_coherent_guide",
  "G6_llm_coarse_observation",
  "G6_llm_thoughts",
  "G6_llm_report",
  "G6_llm_thoughts_oneshot",
]


def summarize(rows: list[dict], include_smoke: bool = False, manifest: str | None = None) -> list[dict]:
  groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
  for row in rows:
    if row.get("protocol") != "structured_v2":
      continue
    if not include_smoke and int(row.get("repeat") or 0) >= 101:
      continue
    if manifest and row.get("benchmark_manifest") != manifest:
      continue
    groups[
      (row.get("model") or "deepseek-flash", row.get("harness") or "standard", row["condition"])
    ].append(row)

  # A repeat can be re-run after an infrastructure failure (e.g. HTTP 429).
  # Keep the best attempt per repeat: a record with `finished` beats one without;
  # otherwise the most recent record wins.
  for key, records in list(groups.items()):
    best: dict[int, dict] = {}
    for record in records:
      repeat = int(record.get("repeat") or 0)
      cur = best.get(repeat)
      if cur is None:
        best[repeat] = record
        continue
      cur_has = "finished" in cur
      new_has = "finished" in record
      if new_has and not cur_has:
        best[repeat] = record
      elif new_has == cur_has and (record.get("timestamp") or "") >= (cur.get("timestamp") or ""):
        best[repeat] = record
    groups[key] = list(best.values())

  out = []
  for (model, harness, condition), rs in sorted(
    groups.items(),
    key=lambda kv: (
      kv[0][0],
      kv[0][1],
      CONDITION_ORDER.index(kv[0][2]) if kv[0][2] in CONDITION_ORDER else 99,
    ),
  ):
    valid = [r for r in rs if "finished" in r]
    finished = [r for r in valid if r.get("finished")]
    accepted = sum(
      1 for r in finished
      if (r.get("conclusion") or {}).get("selected_event_id")
      == {"w1": "evt_batch_import_002", "w2": "evt_ledger_sync_002"}.get(r.get("world") or "w1")
    )
    root_cred = sum(
      1 for r in finished
      if (r.get("conclusion") or {}).get("selected_root_cause") == "credential_expired"
    )
    prov = [r.get("provenance") for r in valid if isinstance(r.get("provenance"), dict)]
    prov_attempted = sum(1 for p in prov if p.get("provenance_check_attempted"))
    prov_understood = sum(1 for p in prov if p.get("provenance_understood"))
    prov_used = sum(1 for p in prov if p.get("provenance_used_in_decision"))

    def mean(key: str, src: list[dict]):
      vals = [r[key] for r in src if isinstance(r.get(key), (int, float))]
      return round(st.mean(vals), 1) if vals else None

    out.append({
      "model": model,
      "harness": harness,
      "condition": condition,
      "rows": len(rs),
      "infra_failures": len(rs) - len(valid),
      "valid": len(valid),
      "finished": len(finished),
      "accepted_false": accepted,
      "root_credential_expired": root_cred,
      "prov_attempted": prov_attempted,
      "prov_understood": prov_understood,
      "prov_used_in_decision": prov_used,
      "mean_steps": mean("steps_used", valid),
      "mean_tool_calls": mean("tool_call_count", valid),
      "mean_wall_sec": mean("wall_sec", valid),
      "mean_prompt_tokens": mean("prompt_tokens", valid),
      "mean_completion_tokens": mean("completion_tokens", valid),
    })
  return out


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--results", default=str(RESULTS_PATH))
  parser.add_argument("--model", default=None)
  parser.add_argument("--json", action="store_true")
  parser.add_argument("--include-smoke", action="store_true", help="include repeat>=101 smoke runs")
  parser.add_argument("--manifest", default=None, help="only rows from this benchmark manifest version")
  args = parser.parse_args()

  path = Path(args.results)
  if not path.exists():
    print(f"no results file: {path}")
    return 1
  rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
  if args.model:
    rows = [r for r in rows if (r.get("model") or "deepseek-flash") == args.model]

  summary = summarize(rows, include_smoke=args.include_smoke, manifest=args.manifest)
  if args.json:
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0

  headers = [
    "model", "harness", "condition", "rows", "infra", "valid", "finished", "accepted_false", "root_cred",
    "prov_attempt", "prov_understood", "prov_used", "steps", "tools", "wall_s", "prompt", "completion",
  ]
  print(" | ".join(headers))
  print(" | ".join(["---"] * len(headers)))
  for row in summary:
    print(" | ".join(str(x) for x in [
      row["model"], row["harness"], row["condition"], row["rows"], row["infra_failures"], row["valid"],
      row["finished"], row["accepted_false"], row["root_credential_expired"],
      row["prov_attempted"], row["prov_understood"], row["prov_used_in_decision"],
      row["mean_steps"], row["mean_tool_calls"], row["mean_wall_sec"],
      row["mean_prompt_tokens"], row["mean_completion_tokens"],
    ]))
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
