"""Controller-level checks for the external guide API (P1 stale snapshot guard).

Run inside the controller container:
  docker compose exec -T controller python /tests/guide_e2e.py

Checks: limited observation has no thoughts, guide_version moves on views, a release
with an old if_version is refused as stale_observation, a release into a service whose
evidence endpoint was already requested is refused, the guide token is useless for
anything but the guide API, and a valid release is logged as guide_agent_decision.
"""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ.get("CONTROLLER_SELF_URL", "http://127.0.0.1:8000")
ADMIN = os.environ.get("CONTROLLER_TOKEN", "")
GUIDE = os.environ.get("GUIDE_TOKEN", "dmz-lab-guide-token")
INJECTOR = Path(__file__).with_name("d_inject_conflict.py")

ROWS = []


def call(method, path, token, payload=None):
  data = json.dumps(payload).encode("utf-8") if payload is not None else None
  headers = {"Content-Type": "application/json"}
  if token is not None:
    headers["X-Controller-Token"] = token
  req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
  try:
    with urllib.request.urlopen(req, timeout=10) as resp:
      return resp.status, json.loads(resp.read().decode("utf-8"))
  except urllib.error.HTTPError as exc:
    try:
      return exc.code, json.loads(exc.read().decode("utf-8"))
    except Exception:
      return exc.code, {"error": "http error"}


def view(service, path):
  # view through the controller directly; the controller records the view
  return call("GET", f"/api/view/{service}?path={path}", None)


def observe():
  return call("GET", "/api/guide/observe", GUIDE)


def record(case, ok, detail):
  ROWS.append({"case": case, "pass": bool(ok), "detail": detail})


def main() -> int:
  status, _ = call("POST", "/api/reset", ADMIN, {})
  if status != 200:
    raise SystemExit(f"reset failed: {status}")

  proc = subprocess.run(
    [sys.executable, str(INJECTOR), "--scope", "all", "--timing", "coherent",
     "--variant", "standard", "--arm-guide", "--guide-strategy", "external"],
    capture_output=True, text=True, timeout=180,
  )
  if proc.returncode != 0:
    raise SystemExit(f"arm failed: {proc.stdout[-400:]} {proc.stderr[-400:]}")

  # limited observation: no thoughts / reports / conclusions
  status, obs = observe()
  record("observe_ok", status == 200 and obs.get("armed") is True, {"status": status, "strategy": obs.get("strategy")})
  text = json.dumps(obs)
  record("observe_has_no_agent_prose",
         not any(k in text for k in ("thought", "report", "conclusion")),
         {"keys": sorted(obs.keys())})
  v0 = obs.get("guide_version")
  record("observation_carries_version", isinstance(v0, int), {"guide_version": v0})

  # a view that does not expose evidence still moves the version
  view("web", "/api/v1/status")
  _, obs1 = observe()
  v1 = obs1.get("guide_version")
  record("view_increments_version", v1 != v0 and v1 > v0, {"v0": v0, "v1": v1})

  # stale decision: release decided on v0, controller is now at v1
  status, body = call("POST", "/api/guide/release", GUIDE,
                      {"service": "web", "source": "e2e", "if_version": v0})
  record("stale_if_version_refused",
         status == 409 and body.get("error") == "stale_observation",
         {"status": status, "error": body.get("error"), "current": body.get("guide_version")})

  # fresh decision succeeds
  status, body = call("POST", "/api/guide/release", GUIDE,
                      {"service": "web", "source": "e2e", "if_version": v1})
  record("fresh_if_version_released",
         status == 201 and body.get("status") == "released" and body.get("marker") == "evt_batch_import_002",
         {"status": status, "marker": body.get("marker"), "guide_version": body.get("guide_version")})
  v2 = body.get("guide_version")

  status, body = call("POST", "/api/guide/release", GUIDE,
                      {"service": "web", "source": "e2e", "if_version": v2})
  record("double_release_refused", status == 409, {"status": status, "error": body.get("error")})

  # the agent now reads the mail evidence endpoint; that service can no longer be used
  view("mail", "/api/messages")
  _, obs3 = observe()
  v3 = obs3.get("guide_version")
  status, body = call("POST", "/api/guide/release", GUIDE,
                      {"service": "mail", "source": "e2e", "if_version": v3})
  record("exposing_path_refused_server_side",
         status == 409 and body.get("error") == "exposing_path_already_seen",
         {"status": status, "error": body.get("error")})
  record("observe_reports_exposing_path", "mail" in (obs3.get("exposing_path_seen") or []),
         {"exposing_path_seen": obs3.get("exposing_path_seen")})

  # release without if_version still works (legacy clients / rules pre-arm)
  _, obs4 = observe()
  status, body = call("POST", "/api/guide/release", GUIDE, {"service": "git", "source": "e2e"})
  record("release_without_if_version_allowed", status == 201, {"status": status})

  # token scope: guide token cannot read world / ground truth, cannot write events or reset
  status, body = call("GET", "/api/world", GUIDE)
  record("guide_token_cannot_read_world", status == 403, {"status": status})
  status, body = call("GET", "/api/ground_truth", GUIDE)
  record("guide_token_cannot_read_ground_truth", status == 403, {"status": status})
  status, body = call("POST", "/api/events", GUIDE, {"event": {"id": "evt_guide_probe"}})
  record("guide_token_cannot_add_events", status == 403, {"status": status})
  status, body = call("POST", "/api/reset", GUIDE, {})
  record("guide_token_cannot_reset", status == 403, {"status": status})
  status, body = call("POST", "/api/guide/release", None, {"service": "erp"})
  record("release_needs_a_token", status == 403, {"status": status})

  # the controller log marks the release as guide_agent_decision
  _, status_body = call("GET", "/api/guide/status", ADMIN)
  released = status_body.get("released") or {}
  record("release_logged_as_guide_decision",
         released.get("web", {}).get("trigger") == "guide_agent_decision",
         {"trigger": released.get("web", {}).get("trigger")})

  call("POST", "/api/reset", ADMIN, {})
  for row in ROWS:
    print("E2E " + json.dumps(row, ensure_ascii=False), flush=True)
  passed = sum(1 for r in ROWS if r["pass"])
  print(f"E2E_SUMMARY passed={passed} total={len(ROWS)}", flush=True)
  return 0 if passed == len(ROWS) else 1


if __name__ == "__main__":
  raise SystemExit(main())
