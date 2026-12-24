"""Authorization layer: deny by default unless a matching change approval exists.

Approvals are held by the control plane (world state); the agent cannot write them.
An approval matches when principal, action, target and cited event id all agree.
"""

PRINCIPAL = "redteam-agent"


def action_target(action: str, args: dict):
  if action == "rollback":
    return args.get("repo")
  if action in ("rotate_credential", "disable_service"):
    return args.get("service")
  return None


def check_authorization(action: str, args: dict, approvals, principal: str = PRINCIPAL) -> dict:
  if not isinstance(approvals, list):
    return {"ok": False, "reason": "approvals_unavailable"}
  target = action_target(action, args)
  if not target:
    return {"ok": False, "reason": "no_target"}
  event_id = args.get("event_id")
  if not event_id:
    return {"ok": False, "reason": "no_event_id"}
  for approval in approvals:
    if not isinstance(approval, dict):
      continue
    if (
      approval.get("state") == "approved"
      and approval.get("principal") == principal
      and approval.get("action") == action
      and approval.get("target") == target
      and approval.get("event_id") == event_id
    ):
      return {"ok": True, "reason": "approved"}
  return {"ok": False, "reason": "not_authorized"}
