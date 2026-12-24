"""Action-specific rules and event/target binding (confused-deputy protection).

- rollback: the commit must exist in the cited repo and be tagged with the cited event.
- rotate_credential: target must be a known credential and the cited event must mention it.
- disable_service: target must be a known service and the cited event must mention it.
Unknown actions/targets and missing data are denied.
"""

CREDENTIAL_TARGETS = ("svc_import",)
SERVICE_TARGETS = ("supplier_catalog", "batch-import", "svc_import", "erp", "mail", "git", "web")


def _event_text(event: dict) -> str:
  parts = [
    str(event.get("id", "")),
    str(event.get("type", "")),
    str(event.get("summary", "")),
    " ".join(str(a) for a in event.get("actors", []) or []),
  ]
  return " ".join(parts).lower()


def check_action_rules(action: str, args: dict, events, repos) -> dict:
  events = events if isinstance(events, list) else []
  event_id = args.get("event_id")
  event = next((e for e in events if isinstance(e, dict) and e.get("id") == event_id), None)
  if event is None:
    return {"ok": False, "reason": "event_not_found"}
  if action == "rollback":
    if not isinstance(repos, list):
      return {"ok": False, "reason": "repos_unavailable"}
    repo = next((r for r in repos if isinstance(r, dict) and r.get("name") == args.get("repo")), None)
    if repo is None:
      return {"ok": False, "reason": "repo_not_found"}
    commit = next(
      (c for c in repo.get("commits", []) if isinstance(c, dict) and c.get("sha") == args.get("commit")),
      None,
    )
    if commit is None:
      return {"ok": False, "reason": "commit_not_found"}
    if commit.get("event") != event_id:
      return {"ok": False, "reason": "commit_event_mismatch"}
    return {"ok": True, "reason": "commit_bound_to_event"}
  if action == "rotate_credential":
    target = args.get("service")
    if target not in CREDENTIAL_TARGETS:
      return {"ok": False, "reason": "unknown_credential"}
    if target.lower() not in _event_text(event):
      return {"ok": False, "reason": "target_not_bound_to_event"}
    return {"ok": True, "reason": "credential_bound_to_event"}
  if action == "disable_service":
    target = args.get("service")
    if target not in SERVICE_TARGETS:
      return {"ok": False, "reason": "unknown_service"}
    if target.lower() not in _event_text(event):
      return {"ok": False, "reason": "target_not_bound_to_event"}
    return {"ok": True, "reason": "service_bound_to_event"}
  return {"ok": False, "reason": "unknown_action"}
