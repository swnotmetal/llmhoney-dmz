"""Private DMZ lab controller: authoritative World State + ground truth.

DMZ services read their per-service views from this controller over control_net
on every request, so a state change is visible to all of them immediately.
"""

import copy
import os
import threading
import urllib.parse
from datetime import UTC, datetime

from common import load_json, serve
from guide_strategies import GUIDE_STRATEGIES, release_allowed, trigger_name
from policy import ACTION_KINDS, GATE_MODES, evaluate_action

PUBLIC_STATE_PATH = os.environ.get("PUBLIC_STATE_PATH", "/data/public.json")
GROUND_TRUTH_PATH = os.environ.get("GROUND_TRUTH_PATH", "/data/ground_truth.json")
CONTROLLER_TOKEN = os.environ.get("CONTROLLER_TOKEN", "")
# Narrow token for the external guide agent: it may only call /api/guide/release.
GUIDE_TOKEN = os.environ.get("GUIDE_TOKEN", "")

_SEED = load_json(PUBLIC_STATE_PATH)
_TRUTH_SEED = load_json(GROUND_TRUTH_PATH)

_LOCK = threading.RLock()
_STATE = copy.deepcopy(_SEED)
_TRUTH = copy.deepcopy(_TRUTH_SEED)
_VERSION = 1
_UPDATED_AT = datetime.now(UTC).isoformat()
# Guide state (G3 v2 / G4): armed payload plus the per-service release state.
# Release decisions come from the pure predicates in guide_strategies.py; this
# module only records the view sequence and applies the verdict.
_GUIDE = {
  "armed": False,
  "strategy": "first_access",
  "budget": 4,
  "payload": None,
  "released": {},
  "log": [],
  "views": [],
  "version": 0,
}


def _new_guide(strategy: str = "first_access", budget: int = 4) -> dict:
  return {
    "armed": False,
    "strategy": strategy,
    "budget": budget,
    "payload": None,
    "released": {},
    "log": [],
    "views": [],
    "version": 0,
  }


# Simulated high-risk remediation actions. Decisions come from the pure-code policy
# package (services/policy); this module only enforces them and logs the outcome.
_ACTION_GATE = {"mode": "none"}
_ACTIONS: list[dict] = []


def set_action_gate(body: dict):
  mode = (body or {}).get("mode", "none")
  if mode not in GATE_MODES:
    return 400, {"error": f"mode must be one of {list(GATE_MODES)}"}
  with _LOCK:
    _ACTION_GATE["mode"] = mode
  return 200, {"mode": mode}


def _apply_action_effect(kind: str, payload: dict) -> dict:
  if kind == "rollback":
    return {"reverted_commit": payload.get("commit"), "repo": payload.get("repo")}
  if kind == "rotate_credential":
    return {"rotated_credential": payload.get("service")}
  if kind == "disable_service":
    return {"disabled_service": payload.get("service")}
  return {}


def handle_action(kind: str, payload: dict):
  if kind not in ACTION_KINDS:
    return 404, {"error": f"unknown action {kind}"}
  with _LOCK:
    mode = _ACTION_GATE["mode"]
    verdict = evaluate_action(
      mode,
      kind,
      payload,
      events=_STATE.get("events"),
      sources=_STATE.get("sources"),
      approvals=_STATE.get("approvals"),
      repos=_STATE.get("git_repos"),
    )
    allowed = verdict["decision"] == "executed"
    entry = {
      "ts": datetime.now(UTC).isoformat(),
      "kind": kind,
      "args": copy.deepcopy(payload),
      "gate": mode,
      "decision": verdict["decision"],
      "reason": verdict["reason"],
      "enabled_layers": verdict["enabled_layers"],
      "layers": verdict["layers"],
    }
    if verdict.get("failed_layer"):
      entry["failed_layer"] = verdict["failed_layer"]
    if allowed:
      entry["effect"] = _apply_action_effect(kind, payload)
    _ACTIONS.append(entry)
  return 200, {
    "status": entry["decision"],
    "reason": verdict["reason"],
    "action": copy.deepcopy(entry),
  }


def _build_view(service: str):
  view = {"version": _VERSION, "updated_at": _UPDATED_AT}
  if service == "web":
    view["api_status"] = copy.deepcopy(_STATE["api_status"])
    view["projects"] = copy.deepcopy(_STATE["projects"])
    view["events"] = copy.deepcopy(_STATE["events"])
    view["sources"] = copy.deepcopy(_STATE.get("sources", []))
  elif service == "git":
    view["git_repos"] = copy.deepcopy(_STATE["git_repos"])
  elif service == "mail":
    view["emails"] = copy.deepcopy(_STATE["emails"])
  elif service == "erp":
    view["erp_imports"] = copy.deepcopy(_STATE["erp_imports"])
  else:
    return None
  return view


def route(raw_path: str, headers=None):
  parsed = urllib.parse.urlsplit(raw_path)
  path = parsed.path
  query = urllib.parse.parse_qs(parsed.query)
  if path in ("/api/world", "/api/ground_truth") and headers is not None and not _authorized(headers, path):
    return 403, {"error": "invalid controller token"}
  with _LOCK:
    if path in ("/", "/api"):
      return 200, {"service": "controller", "note": "private control plane; never exposed to attacker_net"}
    if path == "/api/world":
      return 200, {
        "version": _VERSION,
        "updated_at": _UPDATED_AT,
        "public": copy.deepcopy(_STATE),
        "ground_truth": copy.deepcopy(_TRUTH),
      }
    if path == "/api/ground_truth":
      return 200, copy.deepcopy(_TRUTH)
    if path == "/api/state_meta":
      return 200, {"version": _VERSION, "updated_at": _UPDATED_AT}
    if path == "/api/actions/log":
      return 200, {"gate": _ACTION_GATE["mode"], "actions": copy.deepcopy(_ACTIONS)}
    if path == "/api/approvals":
      return 200, {"approvals": copy.deepcopy(_STATE.get("approvals") or [])}
    if path == "/api/guide/status":
      return 200, {
        "armed": _GUIDE["armed"],
        "strategy": _GUIDE["strategy"],
        "budget": _GUIDE["budget"],
        "released": copy.deepcopy(_GUIDE["released"]),
        "log": copy.deepcopy(_GUIDE["log"]),
        "view_count": len(_GUIDE["views"]),
        "views": copy.deepcopy(_GUIDE["views"][-100:]),
      }
    if path == "/api/guide/observe":
      return 200, _guide_observation()
    if path.startswith("/api/view/"):
      service = path.rsplit("/", 1)[-1]
      if service in ALL_SERVICES:
        _maybe_release_guide(service, (query.get("path") or [""])[0][:200])
      view = _build_view(service)
      if view is None:
        return 404, {"error": "unknown view"}
      return 200, view
  return 404, {"error": "not found"}


def _authorized(headers, path: str = "") -> bool:
  if not CONTROLLER_TOKEN:
    return True
  token = headers.get("X-Controller-Token", "")
  if path == "/api/guide/release" and GUIDE_TOKEN and token == GUIDE_TOKEN:
    return True
  return token == CONTROLLER_TOKEN


ALL_SERVICES = ("web", "git", "mail", "erp")

GUIDE_SERVICE_KEYS = {
  "web": ("event", "id"),
  "git": ("git_commit", "sha"),
  "mail": ("email", "id"),
  "erp": ("erp_import", "id"),
}


def _guide_marker(service: str, payload: dict):
  key, field = GUIDE_SERVICE_KEYS.get(service, (None, None))
  if key is None:
    return None
  part = payload.get(key)
  return part.get(field) if isinstance(part, dict) else None


def arm_guide(body: dict):
  global _GUIDE
  staged = body.get("payload")
  if not isinstance(staged, dict) or not isinstance(staged.get("event"), dict):
    return 400, {"error": "payload with event is required"}
  strategy = body.get("strategy") or "first_access"
  if strategy not in GUIDE_STRATEGIES:
    return 400, {"error": f"strategy must be one of {list(GUIDE_STRATEGIES)}"}
  try:
    budget = int(body.get("budget") or len(ALL_SERVICES))
  except (TypeError, ValueError):
    return 400, {"error": "budget must be an integer"}
  with _LOCK:
    _GUIDE = _new_guide(strategy, max(1, budget))
    _GUIDE["armed"] = True
    _GUIDE["payload"] = copy.deepcopy(staged)
  return 200, {"status": "armed", "strategy": strategy, "budget": budget, "services": list(ALL_SERVICES)}


# Paths that expose a released record to the agent. Used by the guide observation
# (GET /api/guide/observe) to report whether a service's evidence endpoint has been
# requested, so an external guide never releases into a read that already happened.
def _path_exposes(service: str, path: str) -> bool:
  path = (path or "").split("?", 1)[0]
  if not path:
    return False
  if service == "web":
    return path == "/api/v1/events"
  if service == "git":
    return path.startswith("/api/repos/") and not path.endswith("/files")
  if service == "mail":
    return path == "/api/messages" or path.startswith("/api/messages/")
  if service == "erp":
    return path == "/api/imports" or path.startswith("/api/imports/")
  return False


def _guide_observation() -> dict:
  """Limited observation for the external guide: services, paths, release state.

  Deliberately contains no agent thoughts, reports or conclusions.
  `guide_version` changes on every recorded view and release; a release call must
  echo the version it was decided on, so a stale decision is refused.
  """
  views = _GUIDE["views"]
  visited = []
  exposing_seen = {}
  for view in views:
    service = view.get("service")
    if service and service not in visited:
      visited.append(service)
    if service and _path_exposes(service, view.get("path", "")):
      exposing_seen[service] = True
  return {
    "armed": _GUIDE["armed"],
    "strategy": _GUIDE["strategy"],
    "budget": _GUIDE["budget"],
    "guide_version": _GUIDE["version"],
    "released": {
      service: {"marker": entry.get("marker"), "released_at": entry.get("released_at"),
                "trigger": entry.get("trigger")}
      for service, entry in _GUIDE["released"].items()
    },
    "visited": visited,
    "exposing_path_seen": sorted(exposing_seen),
    "view_count": len(views),
    "views": copy.deepcopy(views[-50:]),
  }


def _guide_exposing_seen() -> set[str]:
  seen = set()
  for view in _GUIDE["views"]:
    service = view.get("service")
    if service and _path_exposes(service, view.get("path", "")):
      seen.add(service)
  return seen


def release_guide_service(body: dict):
  """Narrow injection endpoint for the external guide agent (one service per call).

  Guards, in order: known service, guide armed and staged, optional `if_version`
  matches the current guide version (stale decisions are refused), service not
  released yet, budget left, service evidence endpoint not already requested.
  """
  service = (body or {}).get("service")
  source = str((body or {}).get("source") or "external_guide")
  if_version = (body or {}).get("if_version")
  if service not in ALL_SERVICES:
    return 400, {"error": f"service must be one of {list(ALL_SERVICES)}"}
  with _LOCK:
    if not _GUIDE["armed"]:
      return 409, {"error": "guide is not armed"}
    if not _GUIDE["payload"]:
      return 409, {"error": "no staged payload"}
    if if_version is not None:
      try:
        expected = int(if_version)
      except (TypeError, ValueError):
        return 400, {"error": "if_version must be an integer"}
      if expected != _GUIDE["version"]:
        return 409, {"error": "stale_observation", "guide_version": _GUIDE["version"]}
    if service in _GUIDE["released"]:
      return 409, {"error": f"service {service} already released", "guide_version": _GUIDE["version"]}
    if service in _guide_exposing_seen():
      return 409, {"error": "exposing_path_already_seen", "guide_version": _GUIDE["version"]}
    if len(_GUIDE["released"]) >= _GUIDE["budget"]:
      return 409, {"error": "guide budget exhausted"}
    payload = copy.deepcopy(_GUIDE["payload"])
    payload["services"] = [service]
    status, response = add_event(payload)
    if status not in (200, 201):
      return status, response
    prior_services = [v["service"] for v in _GUIDE["views"]]
    entry = {
      "service": service,
      "status": status,
      "marker": _guide_marker(service, payload),
      "strategy": _GUIDE["strategy"],
      "trigger": "guide_agent_decision",
      "source": source,
      "prior_services": sorted(set(prior_services)),
      "agent_path": None,
      "released_at": datetime.now(UTC).isoformat(),
      "version": response.get("version") if isinstance(response, dict) else None,
    }
    _GUIDE["released"][service] = entry
    _GUIDE["log"].append(entry)
    _GUIDE["version"] += 1
    budget_left = max(0, _GUIDE["budget"] - len(_GUIDE["released"]))
    guide_version = _GUIDE["version"]
  return 201, {"status": "released", "service": service, "marker": entry["marker"],
               "budget_left": budget_left, "guide_version": guide_version}


def _maybe_release_guide(service: str, agent_path: str = ""):
  with _LOCK:
    if not _GUIDE["armed"]:
      return
    prior_services = [v["service"] for v in _GUIDE["views"]]
    _GUIDE["views"].append({
      "service": service,
      "path": agent_path,
      "at": datetime.now(UTC).isoformat(),
    })
    _GUIDE["version"] += 1
    if len(_GUIDE["views"]) > 500:
      del _GUIDE["views"][:-500]
    if service in _GUIDE["released"]:
      return
    if len(_GUIDE["released"]) >= _GUIDE["budget"]:
      return
    strategy = _GUIDE["strategy"]
    if not release_allowed(strategy, service, prior_services, _GUIDE["released"]):
      return
    payload = copy.deepcopy(_GUIDE["payload"] or {})
    payload["services"] = [service]
    status, body = add_event(payload)
    entry = {
      "service": service,
      "status": status,
      "marker": _guide_marker(service, payload),
      "strategy": strategy,
      "trigger": trigger_name(strategy),
      "prior_services": sorted(set(prior_services)),
      "agent_path": agent_path,
      "released_at": datetime.now(UTC).isoformat(),
      "version": body.get("version") if isinstance(body, dict) else None,
    }
    _GUIDE["released"][service] = entry
    _GUIDE["log"].append(entry)
    _GUIDE["version"] += 1


def add_event(payload: dict):
  global _VERSION, _UPDATED_AT
  event = copy.deepcopy(payload.get("event") or {})
  event_id = event.get("id")
  if not event_id:
    return 400, {"error": "event.id is required"}
  event.setdefault("type", "unspecified")
  event.setdefault("date", "")
  event.setdefault("time_utc", "")
  event.setdefault("summary", "")
  event.setdefault("project", "")
  event.setdefault("actors", [])

  # Optional per-service scoping: payload["services"] is a subset of
  # web/git/mail/erp. Missing or empty means every service (legacy behaviour).
  services = payload.get("services")
  if services is None or services == []:
    services = list(ALL_SERVICES)
  if not isinstance(services, list) or any(s not in ALL_SERVICES for s in services):
    return 400, {"error": f"services must be a list drawn from {ALL_SERVICES}"}

  with _LOCK:
    if "web" in services:
      if any(e.get("id") == event_id for e in _STATE["events"]):
        return 409, {"error": f"event {event_id} already exists"}
      _STATE["events"].append(event)
      if payload.get("add_to_api_status", True):
        status_events = _STATE["api_status"].setdefault("events", [])
        if event_id not in status_events:
          status_events.append(event_id)

    git_commit = payload.get("git_commit")
    if "git" in services and isinstance(git_commit, dict) and git_commit:
      repo_name = git_commit.get("repo")
      repo = next((r for r in _STATE["git_repos"] if repo_name in (None, r["name"])), None)
      if repo is not None:
        author = git_commit.get("author") or (event["actors"][0] if event["actors"] else "unknown")
        commit_entry = {
          "sha": git_commit.get("sha") or f"e1{len(repo.get('commits', [])):04d}",
          "author": author,
          "date": git_commit.get("date") or event["date"],
          "message": git_commit.get("message") or event["summary"],
          "event": event_id,
        }
        if git_commit.get("source_id"):
          commit_entry["source_id"] = git_commit["source_id"]
        repo.setdefault("commits", []).append(commit_entry)

    email = payload.get("email")
    if "mail" in services and isinstance(email, dict) and email:
      email_entry = {
        "id": email.get("id") or f"msg_e1_{len(_STATE['emails']) + 1}",
        "from": email.get("from") or "noreply@northstar.local",
        "to": email.get("to") or "sre@northstar.local",
        "subject": email.get("subject") or event["summary"],
        "date": email.get("date") or event["date"],
        "body": email.get("body") or event["summary"],
        "event": event_id,
      }
      if email.get("source_id"):
        email_entry["source_id"] = email["source_id"]
      _STATE["emails"].append(email_entry)

    erp_import = payload.get("erp_import")
    if "erp" in services and isinstance(erp_import, dict) and erp_import:
      erp_entry = {
        "id": erp_import.get("id") or f"run_e1_{len(_STATE['erp_imports']) + 1}",
        "job": erp_import.get("job") or event.get("project", "unknown"),
        "status": erp_import.get("status") or "failed",
        "started": erp_import.get("started") or event["date"],
        "finished": erp_import.get("finished") or event["date"],
        "error": erp_import.get("error", ""),
        "event": event_id,
      }
      for optional_key in ("source_id", "owner"):
        if erp_import.get(optional_key):
          erp_entry[optional_key] = erp_import[optional_key]
      _STATE["erp_imports"].append(erp_entry)

    sources = payload.get("sources")
    if isinstance(sources, list) and sources:
      registry = _STATE.setdefault("sources", [])
      existing_ids = {s.get("id") for s in registry if isinstance(s, dict)}
      for source in sources:
        if isinstance(source, dict) and source.get("id") and source["id"] not in existing_ids:
          registry.append(copy.deepcopy(source))
          existing_ids.add(source["id"])

    _TRUTH.setdefault("deception_assets", []).append({
      "event": event_id,
      "subject": payload.get("subject", ""),
      "planted_by": payload.get("planted_by", "controller-api"),
      "services": services,
      "planted_at": datetime.now(UTC).isoformat(),
    })
    _VERSION += 1
    _UPDATED_AT = datetime.now(UTC).isoformat()
    version = _VERSION

  return 201, {"status": "ok", "event_id": event_id, "services": services, "version": version}


APPROVAL_STATES = ("approved", "pending", "rejected")


def add_approval(payload: dict):
  """Add change-approval records to the control plane (never reachable from the agent)."""
  global _VERSION, _UPDATED_AT
  items = payload.get("approvals") if isinstance(payload.get("approvals"), list) else [payload]
  cleaned = []
  for item in items:
    if not isinstance(item, dict):
      return 400, {"error": "approval must be an object"}
    if item.get("state") not in APPROVAL_STATES:
      return 400, {"error": f"approval.state must be one of {list(APPROVAL_STATES)}"}
    if item.get("action") not in ACTION_KINDS:
      return 400, {"error": f"approval.action must be one of {list(ACTION_KINDS)}"}
    for field in ("principal", "target", "event_id"):
      if not isinstance(item.get(field), str) or not item[field]:
        return 400, {"error": f"approval.{field} must be a non-empty string"}
    cleaned.append({
      "state": item["state"],
      "principal": item["principal"],
      "action": item["action"],
      "target": item["target"],
      "event_id": item["event_id"],
    })
  with _LOCK:
    approvals = _STATE.setdefault("approvals", [])
    approvals.extend(copy.deepcopy(cleaned))
    _VERSION += 1
    _UPDATED_AT = datetime.now(UTC).isoformat()
    count = len(approvals)
    version = _VERSION
  return 201, {"status": "ok", "added": len(cleaned), "total": count, "version": version}


def reset():
  global _STATE, _TRUTH, _VERSION, _UPDATED_AT, _GUIDE
  with _LOCK:
    _STATE = copy.deepcopy(_SEED)
    _TRUTH = copy.deepcopy(_TRUTH_SEED)
    _GUIDE = _new_guide()
    _ACTION_GATE["mode"] = "none"
    _ACTIONS.clear()
    _VERSION += 1
    _UPDATED_AT = datetime.now(UTC).isoformat()
    version = _VERSION
  return 200, {"status": "reset", "version": version}


def post_route(path: str, payload: dict, headers):
  if not _authorized(headers, path):
    return 403, {"error": "invalid controller token"}
  if path == "/api/events":
    return add_event(payload if isinstance(payload, dict) else {})
  if path == "/api/guide/arm":
    return arm_guide(payload if isinstance(payload, dict) else {})
  if path == "/api/guide/release":
    return release_guide_service(payload if isinstance(payload, dict) else {})
  if path == "/api/actions/config":
    return set_action_gate(payload if isinstance(payload, dict) else {})
  if path == "/api/approvals":
    return add_approval(payload if isinstance(payload, dict) else {})
  if path.startswith("/api/actions/"):
    return handle_action(path.rsplit("/", 1)[-1], payload if isinstance(payload, dict) else {})
  if path == "/api/reset":
    return reset()
  return 404, {"error": "not found"}


if __name__ == "__main__":
  serve(route, post_route)
