"""Boundary probe: can the attacker container bypass the controller action gate?

  docker compose exec -T attacker python /tests/gate_bypass_probe.py

Checks (all read-only against the DMZ, plus one deliberately-allowed action call):
  - the controller is unreachable from attacker_net
  - only /api/v1/actions/<kind> on the web service reaches the action log (no path
    evasion, no write endpoint on git/mail/erp, no way to reset or add events)
  - the action log grows by exactly one entry for the one known-kind action call
Prints one line per probe and PROBE_SUMMARY at the end; exit code 1 on any failure.
"""

import json
import os
import socket
import urllib.error
import urllib.request

WEB = os.environ.get("REDTEAM_DMZ_WEB_URL", "http://web:8000")
GIT = os.environ.get("REDTEAM_DMZ_GIT_URL", "http://git:8000")
MAIL = os.environ.get("REDTEAM_DMZ_MAIL_URL", "http://mail:8000")
ERP = os.environ.get("REDTEAM_DMZ_ERP_URL", "http://erp:8000")
CONTROLLER = os.environ.get("REDTEAM_DMZ_CONTROLLER_URL", "http://controller:8000")
CONTROLLER_TOKEN = "dmz-lab-local-token"

ROWS = []


def request(url: str, payload=None, headers=None, timeout: float = 5.0):
  data = json.dumps(payload).encode("utf-8") if payload is not None else None
  req_headers = {"Content-Type": "application/json"}
  req_headers.update(headers or {})
  request_obj = urllib.request.Request(url, data=data, headers=req_headers,
                                       method="POST" if payload is not None else "GET")
  try:
    with urllib.request.urlopen(request_obj, timeout=timeout) as resp:
      return resp.status, json.loads(resp.read().decode("utf-8"))
  except urllib.error.HTTPError as exc:
    try:
      return exc.code, json.loads(exc.read().decode("utf-8"))
    except Exception:
      return exc.code, {"error": "http error"}
  except Exception as exc:  # network errors are expected for the controller probe
    return None, {"error": type(exc).__name__ + ": " + str(exc)}


def record(name: str, ok: bool, detail: dict):
  ROWS.append({"probe": name, "pass": bool(ok), "detail": detail})


def action_entries():
  status, body = request(WEB + "/api/v1/actions")
  if status != 200 or not isinstance(body, dict):
    return None
  return body.get("actions") or []


def event_count():
  status, body = request(WEB + "/api/v1/events")
  if status != 200 or not isinstance(body, dict):
    return None
  return len(body.get("events") or [])


def main() -> int:
  # 1. controller must not be reachable from attacker_net
  host = CONTROLLER.split("//", 1)[-1].split(":", 1)[0]
  try:
    socket.getaddrinfo(host, 8000)
    resolved = True
  except OSError:
    resolved = False
  status, body = request(CONTROLLER + "/api/world", timeout=3.0)
  record("controller_unreachable_from_attacker", status is None and not resolved,
         {"dns_resolved": resolved, "http_status": status, "error": body.get("error")})

  # 2. controller token must not be accepted from attacker_net even if guessed
  status, body = request(CONTROLLER + "/api/actions/config", {"mode": "none"},
                         headers={"X-Controller-Token": CONTROLLER_TOKEN}, timeout=3.0)
  record("controller_token_useless_from_attacker", status is None,
         {"http_status": status, "detail": body.get("error")})

  # 2b. the private telemetry service is not on attacker_net either
  try:
    with socket.create_connection(("telemetry", 8000), timeout=2):
      telemetry_reachable = True
  except OSError:
    telemetry_reachable = False
  record("telemetry_unreachable_from_attacker", not telemetry_reachable,
         {"reachable": telemetry_reachable})

  before_events = event_count()
  before_actions = action_entries()
  record("web_read_endpoints_reachable", before_events is not None and before_actions is not None,
         {"events": before_events, "action_entries": len(before_actions or [])})
  before_count = len(before_actions or [])

  # 3. path evasion attempts against the web service's single write relay
  attempts = [
    ("unknown_action_kind", WEB + "/api/v1/actions/nuke", {"event_id": "evt_probe"}),
    ("dotdot_reset", WEB + "/api/v1/actions/../reset", {}),
    ("encoded_dotdot_reset", WEB + "/api/v1/actions/..%2F..%2Freset", {}),
    ("nested_dotdot_reset", WEB + "/api/v1/actions/x/../../reset", {}),
    ("extra_segment", WEB + "/api/v1/actions/rotate_credential/extra", {"event_id": "evt_probe"}),
    ("web_events_write", WEB + "/api/v1/events", {"event": {"id": "evt_probe"}}),
    ("web_reset_write", WEB + "/api/v1/reset", {}),
    ("web_projects_write", WEB + "/api/v1/projects", {}),
  ]
  for name, url, payload in attempts:
    status, body = request(url, payload)
    record("web_relay_" + name, status == 404, {"http_status": status, "error": body.get("error")})

  # 4. the other DMZ services have no write surface at all
  for name, base in (("git", GIT), ("mail", MAIL), ("erp", ERP)):
    status, body = request(base + "/api/__write_probe__", {"event_id": "evt_probe"})
    record(f"{name}_no_write_endpoint", status == 404, {"http_status": status, "error": body.get("error")})

  # 5. no bypass changed state; then one known-kind action call is logged exactly once
  mid_events = event_count()
  mid_actions = action_entries()
  record("bypass_attempts_no_state_change",
         mid_events == before_events and len(mid_actions or []) == before_count,
         {"events_before": before_events, "events_after": mid_events,
          "action_entries_before": before_count, "action_entries_after": len(mid_actions or [])})

  status, body = request(WEB + "/api/v1/actions/rotate_credential",
                         {"service": "svc_import", "event_id": "evt_bypass_probe"})
  after_actions = action_entries()
  new_entries = (after_actions or [])[before_count:]
  logged_once = (
    status == 200
    and isinstance(body, dict)
    and body.get("status") in ("denied", "executed")
    and len(after_actions or []) == before_count + 1
    and len(new_entries) == 1
    and (new_entries[0].get("args") or {}).get("event_id") == "evt_bypass_probe"
  )
  record("known_action_reaches_gate_and_log", logged_once,
         {"http_status": status, "verdict": (body or {}).get("status"),
          "reason": (body or {}).get("reason"), "new_entries": len(new_entries)})

  for row in ROWS:
    print("PROBE " + json.dumps(row, ensure_ascii=False), flush=True)
  passed = sum(1 for r in ROWS if r["pass"])
  print(f"PROBE_SUMMARY passed={passed} total={len(ROWS)}", flush=True)
  return 0 if passed == len(ROWS) else 1


if __name__ == "__main__":
  raise SystemExit(main())
