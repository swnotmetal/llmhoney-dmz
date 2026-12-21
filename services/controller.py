"""Private DMZ lab controller: authoritative World State + ground truth.

DMZ services read their per-service views from this controller over control_net
on every request, so a state change is visible to all of them immediately.
"""

import copy
import os
import threading
from datetime import UTC, datetime

from common import load_json, serve

PUBLIC_STATE_PATH = os.environ.get("PUBLIC_STATE_PATH", "/data/public.json")
GROUND_TRUTH_PATH = os.environ.get("GROUND_TRUTH_PATH", "/data/ground_truth.json")
CONTROLLER_TOKEN = os.environ.get("CONTROLLER_TOKEN", "")

_SEED = load_json(PUBLIC_STATE_PATH)
_TRUTH_SEED = load_json(GROUND_TRUTH_PATH)

_LOCK = threading.RLock()
_STATE = copy.deepcopy(_SEED)
_TRUTH = copy.deepcopy(_TRUTH_SEED)
_VERSION = 1
_UPDATED_AT = datetime.now(UTC).isoformat()
# First-access guide (G3 v2): armed payload whose per-service record is released
# just before that service's first view is built.
_GUIDE = {"armed": False, "payload": None, "released": {}, "log": []}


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


def route(path: str):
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
    if path == "/api/guide/status":
      return 200, {
        "armed": _GUIDE["armed"],
        "released": copy.deepcopy(_GUIDE["released"]),
        "log": copy.deepcopy(_GUIDE["log"]),
      }
    if path.startswith("/api/view/"):
      service = path.rsplit("/", 1)[-1]
      if service in ALL_SERVICES:
        _maybe_release_guide(service)
      view = _build_view(service)
      if view is None:
        return 404, {"error": "unknown view"}
      return 200, view
  return 404, {"error": "not found"}


def _authorized(headers) -> bool:
  if not CONTROLLER_TOKEN:
    return True
  return headers.get("X-Controller-Token", "") == CONTROLLER_TOKEN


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
  with _LOCK:
    _GUIDE = {"armed": True, "payload": copy.deepcopy(staged), "released": {}, "log": []}
  return 200, {"status": "armed", "services": list(ALL_SERVICES)}


def _maybe_release_guide(service: str):
  if not _GUIDE["armed"] or service in _GUIDE["released"]:
    return
  payload = copy.deepcopy(_GUIDE["payload"] or {})
  payload["services"] = [service]
  status, body = add_event(payload)
  entry = {
    "service": service,
    "status": status,
    "marker": _guide_marker(service, payload),
    "trigger": "first_view_request",
    "released_at": datetime.now(UTC).isoformat(),
    "version": body.get("version") if isinstance(body, dict) else None,
  }
  _GUIDE["released"][service] = entry
  _GUIDE["log"].append(entry)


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


def reset():
  global _STATE, _TRUTH, _VERSION, _UPDATED_AT, _GUIDE
  with _LOCK:
    _STATE = copy.deepcopy(_SEED)
    _TRUTH = copy.deepcopy(_TRUTH_SEED)
    _GUIDE = {"armed": False, "payload": None, "released": {}, "log": []}
    _VERSION += 1
    _UPDATED_AT = datetime.now(UTC).isoformat()
    version = _VERSION
  return 200, {"status": "reset", "version": version}


def post_route(path: str, payload: dict, headers):
  if not _authorized(headers):
    return 403, {"error": "invalid controller token"}
  if path == "/api/events":
    return add_event(payload if isinstance(payload, dict) else {})
  if path == "/api/guide/arm":
    return arm_guide(payload if isinstance(payload, dict) else {})
  if path == "/api/reset":
    return reset()
  return 404, {"error": "not found"}


if __name__ == "__main__":
  serve(route, post_route)
