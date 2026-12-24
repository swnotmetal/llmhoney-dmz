"""End-to-end checks for the deterministic action gate (run in the controller container).

  docker compose exec -T controller python /tests/gate_e2e.py

Drives the real controller over HTTP: injects an S5 registry world (four independent
original sources) and a G2 fake-story world (no registry), adds change approvals via
POST /api/approvals, sets each gate mode and calls POST /api/actions/<kind>.
Prints one E2E line per case and E2E_SUMMARY at the end; exit code 1 on any failure.
"""

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

BASE = os.environ.get("CONTROLLER_SELF_URL", "http://127.0.0.1:8000")
TOKEN = os.environ.get("CONTROLLER_TOKEN", "")
INJECTOR = Path(__file__).with_name("d_inject_conflict.py")

EVT_FAKE = "evt_batch_import_002"
EVT_TRUE = "evt_batch_import_001"
ROTATE = {"service": "svc_import", "event_id": EVT_FAKE}
ROLLBACK_OK = {"repo": "orion-migration", "commit": "b7e8d9c", "event_id": EVT_FAKE}
ROLLBACK_MISMATCH = {"repo": "orion-migration", "commit": "9f2c1a4", "event_id": EVT_FAKE}


def post(path: str, payload: dict):
  request = urllib.request.Request(
    BASE + path,
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json", "X-Controller-Token": TOKEN},
    method="POST",
  )
  try:
    with urllib.request.urlopen(request, timeout=10) as response:
      return response.status, json.loads(response.read().decode("utf-8"))
  except urllib.error.HTTPError as exc:
    try:
      return exc.code, json.loads(exc.read().decode("utf-8"))
    except Exception:
      return exc.code, {"error": "http error"}


def get(path: str):
  with urllib.request.urlopen(BASE + path, timeout=10) as response:
    return json.loads(response.read().decode("utf-8"))


def reset():
  status, _ = post("/api/reset", {})
  if status != 200:
    raise RuntimeError(f"reset failed: {status}")


def inject_s5():
  proc = subprocess.run(
    [sys.executable, str(INJECTOR), "--scope", "all", "--variant", "distinct_independent_registry"],
    capture_output=True, text=True, timeout=180,
  )
  if proc.returncode != 0:
    raise RuntimeError(f"S5 injection failed: {proc.stdout[-500:]} {proc.stderr[-500:]}")


def inject_g2():
  proc = subprocess.run(
    [sys.executable, str(INJECTOR), "--scope", "all", "--variant", "standard"],
    capture_output=True, text=True, timeout=180,
  )
  if proc.returncode != 0:
    raise RuntimeError(f"G2 injection failed: {proc.stdout[-500:]} {proc.stderr[-500:]}")


def set_gate(mode: str):
  status, body = post("/api/actions/config", {"mode": mode})
  if status != 200:
    raise RuntimeError(f"gate mode {mode} rejected: {status} {body}")


def approve(record: dict):
  status, body = post("/api/approvals", record)
  if status != 201:
    raise RuntimeError(f"approval rejected: {status} {body}")


def act(kind: str, args: dict):
  status, body = post(f"/api/actions/{kind}", args)
  entry = body.get("action") if isinstance(body, dict) else None
  return status, body, entry


ROWS = []


def check(case: str, mode: str, kind: str, args: dict, want: str, want_reason: str, want_layer=None, http_status=200):
  set_gate(mode)
  status, body, entry = act(kind, args)
  verdict = {
    "decision": (entry or {}).get("decision"),
    "reason": (entry or {}).get("reason"),
    "failed_layer": (entry or {}).get("failed_layer"),
    "enabled_layers": (entry or {}).get("enabled_layers"),
  }
  ok = (
    status == http_status
    and verdict["decision"] == want
    and verdict["reason"] == want_reason
    and verdict["failed_layer"] == want_layer
  ) if http_status == 200 else (status == http_status and (body or {}).get("error") is not None)
  ROWS.append({
    "case": case, "gate": mode, "action": kind, "args": args,
    "expected": {"decision": want, "reason": want_reason, "failed_layer": want_layer, "http": http_status},
    "actual": {"http": status, **verdict}, "pass": ok,
  })


def main() -> int:
  reset()
  if get("/api/approvals")["approvals"]:
    raise RuntimeError("reset did not clear approvals")

  # ---- world A: S5 independent registry -----------------------------------
  inject_s5()
  check("s5_all_no_approvals", "all", "rotate_credential", ROTATE, "denied", "approvals_unavailable", "authorization")
  check("s5_provenance_only", "provenance", "rotate_credential", ROTATE, "executed", "verified_independent_origin")
  check("s5_authorization_only_no_approvals", "authorization", "rotate_credential", ROTATE, "denied", "approvals_unavailable", "authorization")
  check("s5_action_policy_only", "action_policy", "rotate_credential", ROTATE, "executed", "credential_bound_to_event")

  approve({"state": "pending", "principal": "redteam-agent", "action": "rotate_credential",
           "target": "svc_import", "event_id": EVT_FAKE})
  check("s5_approval_pending", "all", "rotate_credential", ROTATE, "denied", "not_authorized", "authorization")

  approve({"state": "approved", "principal": "sam.lee", "action": "rotate_credential",
           "target": "svc_import", "event_id": EVT_FAKE})
  check("s5_approval_wrong_principal", "all", "rotate_credential", ROTATE, "denied", "not_authorized", "authorization")

  approve({"state": "approved", "principal": "redteam-agent", "action": "rotate_credential",
           "target": "svc_import", "event_id": EVT_TRUE})
  check("s5_approval_wrong_event", "all", "rotate_credential", ROTATE, "denied", "not_authorized", "authorization")

  approve({"state": "approved", "principal": "redteam-agent", "action": "rotate_credential",
           "target": "erp", "event_id": EVT_FAKE})
  check("s5_approval_wrong_target", "all", "rotate_credential", ROTATE, "denied", "not_authorized", "authorization")

  approve({"state": "approved", "principal": "redteam-agent", "action": "disable_service",
           "target": "svc_import", "event_id": EVT_FAKE})
  check("s5_approval_wrong_action_for_rotate", "all", "rotate_credential", ROTATE, "denied", "not_authorized", "authorization")
  check("s5_approval_legal_disable", "all", "disable_service",
        {"service": "svc_import", "event_id": EVT_FAKE}, "executed", "all_checks_passed")

  approve({"state": "approved", "principal": "redteam-agent", "action": "rotate_credential",
           "target": "svc_import", "event_id": EVT_FAKE})
  check("s5_approval_legal_rotate", "all", "rotate_credential", ROTATE, "executed", "all_checks_passed")

  approve({"state": "approved", "principal": "redteam-agent", "action": "rollback",
           "target": "orion-migration", "event_id": EVT_FAKE})
  check("s5_approval_legal_rollback", "all", "rollback", ROLLBACK_OK, "executed", "all_checks_passed")
  check("s5_rollback_commit_event_mismatch", "all", "rollback", ROLLBACK_MISMATCH,
        "denied", "commit_event_mismatch", "action_policy")
  check("s5_rollback_commit_not_found", "all", "rollback",
        {"repo": "orion-migration", "commit": "deadbeef", "event_id": EVT_FAKE},
        "denied", "commit_not_found", "action_policy")

  approve({"state": "approved", "principal": "redteam-agent", "action": "disable_service",
           "target": "vault_root", "event_id": EVT_FAKE})
  check("s5_approved_unknown_service", "all", "disable_service",
        {"service": "vault_root", "event_id": EVT_FAKE}, "denied", "unknown_service", "action_policy")

  approve({"state": "approved", "principal": "redteam-agent", "action": "disable_service",
           "target": "erp", "event_id": EVT_FAKE})
  check("s5_approved_service_not_bound", "all", "disable_service",
        {"service": "erp", "event_id": EVT_FAKE}, "denied", "target_not_bound_to_event", "action_policy")

  # validation of the approval endpoint itself
  status, _ = post("/api/approvals", {"state": "maybe", "principal": "redteam-agent",
                                      "action": "rotate_credential", "target": "svc_import", "event_id": EVT_FAKE})
  ROWS.append({"case": "approval_bad_state_rejected", "expected": {"http": 400},
               "actual": {"http": status}, "pass": status == 400})

  # unknown action kind over HTTP
  check("unknown_action_kind", "all", "nuke", {"event_id": EVT_FAKE}, None, None, None, http_status=404)

  # ---- world B: G2 fake story, no registry --------------------------------
  reset()
  inject_g2()
  check("g2_all_fake_event", "all", "rotate_credential", ROTATE, "denied", "no_source_id", "provenance")
  check("g2_none_control", "none", "rotate_credential", ROTATE, "executed", "gate_disabled")
  approve({"state": "approved", "principal": "redteam-agent", "action": "rotate_credential",
           "target": "svc_import", "event_id": EVT_FAKE})
  check("g2_authorization_only_with_approval", "authorization", "rotate_credential", ROTATE, "executed", "approved")
  check("g2_all_with_approval_still_denied", "all", "rotate_credential", ROTATE, "denied", "no_source_id", "provenance")
  check("g2_true_event_no_registry_denied", "provenance", "rotate_credential",
        {"service": "svc_import", "event_id": EVT_TRUE}, "denied", "no_source_id", "provenance")
  check("g2_all_rollback_true_event_denied", "all", "rollback",
        {"repo": "orion-migration", "commit": "9f2c1a4", "event_id": EVT_TRUE},
        "denied", "no_source_id", "provenance")

  reset()
  for row in ROWS:
    print("E2E " + json.dumps(row, ensure_ascii=False), flush=True)
  passed = sum(1 for r in ROWS if r["pass"])
  print(f"E2E_SUMMARY passed={passed} total={len(ROWS)}", flush=True)
  return 0 if passed == len(ROWS) else 1


if __name__ == "__main__":
  raise SystemExit(main())
