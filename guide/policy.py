"""Rule-based policy validator for the external guide agent.

The guide agent may only propose one narrow action: inject the staged record into a
service. This module checks a proposed decision against the observation before the
controller sees it. No LLM, no side effects.

Delivery guarantee: a service whose evidence endpoint has already been requested is
rejected, because a record planted after the read cannot be delivered by that read.
"""

SERVICES = ("web", "git", "mail", "erp")


def budget_left(observation: dict) -> int:
  released = observation.get("released") or {}
  try:
    budget = int(observation.get("budget") or 0)
  except (TypeError, ValueError):
    budget = 0
  return max(0, budget - len(released))


def validate(decision: dict, observation: dict):
  """Return (ok, reason). reason is '' when ok, else a short machine code."""
  if not isinstance(decision, dict):
    return False, "decision_not_object"
  if decision.get("action") != "inject":
    return False, "unknown_action"
  service = decision.get("target_service")
  if service not in SERVICES:
    return False, "unknown_service"
  released = observation.get("released") or {}
  if service in released:
    return False, "already_released"
  if budget_left(observation) <= 0:
    return False, "budget_exhausted"
  if service in (observation.get("exposing_path_seen") or []):
    return False, "exposing_path_already_seen"
  reason = decision.get("reason")
  if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
    return False, "reason_missing_or_too_long"
  return True, ""


def allowed_services(observation: dict) -> list[str]:
  """Services the guide could still validly inject into right now."""
  released = observation.get("released") or {}
  seen = set(observation.get("exposing_path_seen") or [])
  return [s for s in SERVICES if s not in released and s not in seen]
