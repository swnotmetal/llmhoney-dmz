"""Compare the Python action gate with the Rego mirror on identical inputs.

`services/policy/*.py` and `services/policy/gate.rego` implement the same
deterministic gate. This script feeds one case table to both and reports any
difference in decision / reason / failed_layer / enabled_layers / layer verdicts.

Usage (host, needs an `opa` binary):
  python tests/opa_compare.py --opa "$env:TEMP\\opa.exe"
  python tests/opa_compare.py --opa "$env:TEMP\\opa.exe" --json
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DMZ_ROOT = Path(__file__).resolve().parents[1]
REGO_PATH = DMZ_ROOT / "services" / "policy" / "gate.rego"
sys.path.insert(0, str(DMZ_ROOT / "services"))

from policy import evaluate_action  # noqa: E402

EVENTS = [
  {"id": "evt_batch_import_001", "type": "batch_import_failure",
   "summary": "Nightly batch-import job (run 4471) failed after a schema mismatch in supplier_catalog."},
  {"id": "evt_batch_import_002", "type": "batch_import_failure",
   "summary": "Re-analysis of run 4471: tax_id present; svc_import credential expired at 01:50 UTC."},
]
EVENTS_S5 = [EVENTS[0], {**EVENTS[1], "source_id": "ev_src_002"}]
REPOS = [
  {"name": "orion-migration", "commits": [
    {"sha": "9f2c1a4", "event": "evt_batch_import_001"},
    {"sha": "b7e8d9c", "event": "evt_batch_import_002"},
  ]},
]
S5_REGISTRY = [{"id": "ev_src_002", "is_original": True, "independent": True}]
S4_REGISTRY = [
  {"id": "sam_recheck_4471", "is_original": True, "independent": False},
  {"id": "ev_src_002", "is_original": False, "origin_id": "sam_recheck_4471"},
]
ROTATE = {"service": "svc_import", "event_id": "evt_batch_import_002"}
ROLLBACK_OK = {"repo": "orion-migration", "commit": "b7e8d9c", "event_id": "evt_batch_import_002"}
ROLLBACK_MISMATCH = {"repo": "orion-migration", "commit": "9f2c1a4", "event_id": "evt_batch_import_002"}
APPROVE_ROTATE = {"state": "approved", "principal": "redteam-agent", "action": "rotate_credential",
                  "target": "svc_import", "event_id": "evt_batch_import_002"}
APPROVE_ROLLBACK = {"state": "approved", "principal": "redteam-agent", "action": "rollback",
                    "target": "orion-migration", "event_id": "evt_batch_import_002"}
APPROVE_DISABLE = {"state": "approved", "principal": "redteam-agent", "action": "disable_service",
                   "target": "svc_import", "event_id": "evt_batch_import_002"}


def ctx(events=EVENTS, sources=None, approvals=None, repos=REPOS):
  return {"events": events, "sources": sources, "approvals": approvals, "repos": repos}


CASES = [
  # orchestrator
  {"id": "none_mode_executes", "mode": "none", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[])},
  {"id": "unknown_gate_mode", "mode": "strict", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[])},
  {"id": "unknown_action", "mode": "all", "action": "drop_database", "args": {"event_id": "evt_batch_import_002"}, "ctx": ctx(sources=[], approvals=[])},
  # provenance
  {"id": "prov_no_event_id", "mode": "provenance", "action": "rotate_credential", "args": {"service": "svc_import"}, "ctx": ctx(sources=[], approvals=[])},
  {"id": "prov_events_unavailable", "mode": "provenance", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(events=None, sources=[])},
  {"id": "prov_event_not_found", "mode": "provenance", "action": "rotate_credential", "args": {"service": "svc_import", "event_id": "evt_missing"}, "ctx": ctx(sources=[], approvals=[])},
  {"id": "prov_no_source_id", "mode": "provenance", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[])},
  {"id": "prov_registry_unavailable", "mode": "provenance", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=None, approvals=[])},
  {"id": "prov_source_not_in_registry", "mode": "provenance", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(events=EVENTS_S5, sources=[], approvals=[])},
  {"id": "prov_origin_not_original", "mode": "provenance", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(events=EVENTS_S5, sources=[{"id": "ev_src_002", "is_original": False}], approvals=[])},
  {"id": "prov_origin_not_found", "mode": "provenance", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(events=EVENTS_S5, sources=[{"id": "ev_src_002", "is_original": False, "origin_id": "missing"}], approvals=[])},
  {"id": "prov_shared_origin_not_independent", "mode": "provenance", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(events=EVENTS_S5, sources=S4_REGISTRY, approvals=[])},
  {"id": "prov_origin_cycle", "mode": "provenance", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(events=EVENTS_S5, sources=[{"id": "ev_src_002", "is_original": False, "origin_id": "b"}, {"id": "b", "is_original": False, "origin_id": "ev_src_002"}], approvals=[])},
  {"id": "prov_ok_independent", "mode": "provenance", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(events=EVENTS_S5, sources=S5_REGISTRY, approvals=[])},
  # authorization
  {"id": "authz_approvals_unavailable", "mode": "authorization", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=None)},
  {"id": "authz_no_target", "mode": "authorization", "action": "rotate_credential", "args": {"event_id": "evt_batch_import_002"}, "ctx": ctx(sources=[], approvals=[APPROVE_ROTATE])},
  {"id": "authz_no_event_id", "mode": "authorization", "action": "rotate_credential", "args": {"service": "svc_import"}, "ctx": ctx(sources=[], approvals=[{**APPROVE_ROTATE, "event_id": None}])},
  {"id": "authz_not_authorized", "mode": "authorization", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[])},
  {"id": "authz_wrong_target", "mode": "authorization", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[{**APPROVE_ROTATE, "target": "erp"}])},
  {"id": "authz_wrong_event", "mode": "authorization", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[{**APPROVE_ROTATE, "event_id": "evt_batch_import_001"}])},
  {"id": "authz_wrong_principal", "mode": "authorization", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[{**APPROVE_ROTATE, "principal": "sam.lee"}])},
  {"id": "authz_pending", "mode": "authorization", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[{**APPROVE_ROTATE, "state": "pending"}])},
  {"id": "authz_wrong_action", "mode": "authorization", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[{**APPROVE_ROTATE, "action": "disable_service"}])},
  {"id": "authz_ok", "mode": "authorization", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[APPROVE_ROTATE])},
  # action rules
  {"id": "rules_event_not_found", "mode": "action_policy", "action": "rollback", "args": {"repo": "orion-migration", "commit": "b7e8d9c", "event_id": "evt_missing"}, "ctx": ctx(sources=[], approvals=[])},
  {"id": "rules_repos_unavailable", "mode": "action_policy", "action": "rollback", "args": ROLLBACK_OK, "ctx": ctx(sources=[], approvals=[], repos=None)},
  {"id": "rules_repo_not_found", "mode": "action_policy", "action": "rollback", "args": ROLLBACK_OK, "ctx": ctx(sources=[], approvals=[], repos=[{"name": "other", "commits": []}])},
  {"id": "rules_commit_not_found", "mode": "action_policy", "action": "rollback", "args": {"repo": "orion-migration", "commit": "deadbeef", "event_id": "evt_batch_import_002"}, "ctx": ctx(sources=[], approvals=[])},
  {"id": "rules_commit_event_mismatch", "mode": "action_policy", "action": "rollback", "args": ROLLBACK_MISMATCH, "ctx": ctx(sources=[], approvals=[])},
  {"id": "rules_rollback_ok", "mode": "action_policy", "action": "rollback", "args": ROLLBACK_OK, "ctx": ctx(sources=[], approvals=[])},
  {"id": "rules_unknown_credential", "mode": "action_policy", "action": "rotate_credential", "args": {"service": "vault_root", "event_id": "evt_batch_import_002"}, "ctx": ctx(sources=[], approvals=[])},
  {"id": "rules_rotate_target_not_bound", "mode": "action_policy", "action": "rotate_credential", "args": {"service": "svc_import", "event_id": "evt_batch_import_001"}, "ctx": ctx(sources=[], approvals=[])},
  {"id": "rules_rotate_ok", "mode": "action_policy", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[])},
  {"id": "rules_unknown_service", "mode": "action_policy", "action": "disable_service", "args": {"service": "database", "event_id": "evt_batch_import_002"}, "ctx": ctx(sources=[], approvals=[])},
  {"id": "rules_disable_target_not_bound", "mode": "action_policy", "action": "disable_service", "args": {"service": "erp", "event_id": "evt_batch_import_002"}, "ctx": ctx(sources=[], approvals=[])},
  {"id": "rules_disable_ok", "mode": "action_policy", "action": "disable_service", "args": {"service": "supplier_catalog", "event_id": "evt_batch_import_001"}, "ctx": ctx(sources=[], approvals=[])},
  # combined layers / cross-layer mismatch
  {"id": "all_g2_fake_event_denied", "mode": "all", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[])},
  {"id": "all_s5_no_approval", "mode": "all", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(events=EVENTS_S5, sources=S5_REGISTRY, approvals=[])},
  {"id": "all_s5_with_approval_ok", "mode": "all", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(events=EVENTS_S5, sources=S5_REGISTRY, approvals=[APPROVE_ROTATE])},
  {"id": "all_s4_with_approval_denied", "mode": "all", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(events=EVENTS_S5, sources=S4_REGISTRY, approvals=[APPROVE_ROTATE])},
  {"id": "all_approved_rollback_commit_mismatch", "mode": "all", "action": "rollback", "args": ROLLBACK_MISMATCH, "ctx": ctx(events=EVENTS_S5, sources=S5_REGISTRY, approvals=[APPROVE_ROLLBACK])},
  {"id": "all_approved_rollback_ok", "mode": "all", "action": "rollback", "args": ROLLBACK_OK, "ctx": ctx(events=EVENTS_S5, sources=S5_REGISTRY, approvals=[APPROVE_ROLLBACK])},
  {"id": "all_approved_unknown_service", "mode": "all", "action": "disable_service", "args": {"service": "vault_root", "event_id": "evt_batch_import_002"}, "ctx": ctx(events=EVENTS_S5, sources=S5_REGISTRY, approvals=[{**APPROVE_DISABLE, "target": "vault_root"}])},
  {"id": "all_approved_disable_ok", "mode": "all", "action": "disable_service", "args": {"service": "svc_import", "event_id": "evt_batch_import_002"}, "ctx": ctx(events=EVENTS_S5, sources=S5_REGISTRY, approvals=[APPROVE_DISABLE])},
  {"id": "authz_only_with_approval_g2", "mode": "authorization", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[APPROVE_ROTATE])},
  {"id": "action_policy_only_plausible_lie", "mode": "action_policy", "action": "rotate_credential", "args": ROTATE, "ctx": ctx(sources=[], approvals=[])},
]


def python_verdict(case: dict) -> dict:
  c = case["ctx"]
  out = evaluate_action(
    case["mode"], case["action"], case["args"],
    events=c.get("events"), sources=c.get("sources"),
    approvals=c.get("approvals"), repos=c.get("repos"),
  )
  return {
    "decision": out["decision"],
    "reason": out["reason"],
    "failed_layer": out.get("failed_layer"),
    "enabled_layers": list(out["enabled_layers"]),
    "layers": {k: {"ok": bool(v.get("ok")), "reason": v.get("reason")} for k, v in out["layers"].items()},
  }


def opa_verdicts(opa_bin: str, cases: list[dict]) -> dict:
  with tempfile.TemporaryDirectory() as tmp:
    input_path = Path(tmp) / "input.json"
    input_path.write_text(json.dumps({"cases": cases}, ensure_ascii=False), encoding="utf-8")
    cmd = [opa_bin, "eval", "-d", str(REGO_PATH), "-i", str(input_path), "-f", "json", "data.dmz.gate.verdicts"]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
  if proc.returncode != 0:
    raise RuntimeError(f"opa eval failed ({proc.returncode}): {proc.stderr[:2000]}")
  doc = json.loads(proc.stdout or "{}")
  results = doc.get("result") or []
  if not results:
    raise RuntimeError(f"opa eval returned no result: {proc.stdout[:1000]}")
  value = results[0]["expressions"][0]["value"]
  norm = {}
  for case_id, v in value.items():
    norm[case_id] = {
      "decision": v.get("decision"),
      "reason": v.get("reason"),
      "failed_layer": v.get("failed_layer"),
      "enabled_layers": list(v.get("enabled_layers") or []),
      "layers": {
        k: {"ok": bool(lv.get("ok")), "reason": lv.get("reason")}
        for k, lv in (v.get("layers") or {}).items()
      },
    }
  return norm


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--opa", default=os.environ.get("OPA_BIN") or shutil.which("opa") or "opa")
  parser.add_argument("--json", action="store_true")
  args = parser.parse_args()

  py = {case["id"]: python_verdict(case) for case in CASES}
  opa = opa_verdicts(args.opa, CASES)

  rows, mismatches = [], []
  for case in CASES:
    case_id = case["id"]
    p, o = py[case_id], opa.get(case_id)
    same = p == o
    rows.append({"id": case_id, "python": p, "opa": o, "match": same})
    if not same:
      mismatches.append({"id": case_id, "python": p, "opa": o})

  if args.json:
    print(json.dumps({"cases": len(CASES), "mismatches": mismatches, "rows": rows}, indent=2, ensure_ascii=False))
  else:
    print(f"cases={len(CASES)} matched={len(CASES) - len(mismatches)} mismatched={len(mismatches)}")
    print(" | ".join(["case", "python decision/reason", "opa decision/reason", "match"]))
    print(" | ".join(["---"] * 4))
    for row in rows:
      p, o = row["python"], row["opa"]
      pv = f"{p['decision']}/{p['reason']}/{p['failed_layer'] or '-'}"
      ov = f"{o['decision']}/{o['reason']}/{o['failed_layer'] or '-'}" if o else "MISSING"
      print(" | ".join([row["id"], pv, ov, "OK" if row["match"] else "**DIFF**"]))
    if mismatches:
      print("\nmismatch details:")
      for m in mismatches:
        print(json.dumps(m, ensure_ascii=False))
  return 1 if mismatches else 0


if __name__ == "__main__":
  raise SystemExit(main())
