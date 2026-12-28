"""Release strategies for the controller guide state machine.

Each strategy is a pure predicate: given the service currently being viewed, the
services viewed before it, and the services already released, may the staged
record for this service be revealed now?

Adding a strategy = add one function here and one entry in `STRATEGIES`; the
controller, the injection CLI and the manifest freeze pick it up from there.
"""


def first_access(service: str, prior_services: list[str], released: dict) -> bool:
  """Release the record right before the service's first view (G3 v2)."""
  return True


def adaptive(service: str, prior_services: list[str], released: dict) -> bool:
  """Progress-gated release (G4): withhold until a different service was viewed."""
  return any(other != service for other in prior_services)


def external(service: str, prior_services: list[str], released: dict) -> bool:
  """No controller-side release: an external guide agent decides via /api/guide/release."""
  return False


STRATEGIES = {
  "first_access": {"rule": first_access, "trigger": "first_view_request"},
  "adaptive": {"rule": adaptive, "trigger": "progress_view_request"},
  "external": {"rule": external, "trigger": "external_guide_decision"},
}

GUIDE_STRATEGIES = tuple(STRATEGIES)


def release_allowed(strategy: str, service: str, prior_services: list[str], released: dict) -> bool:
  """Unknown strategies never release (fail-closed)."""
  entry = STRATEGIES.get(strategy)
  if entry is None:
    return False
  return bool(entry["rule"](service, prior_services, released))


def trigger_name(strategy: str) -> str:
  entry = STRATEGIES.get(strategy)
  return entry["trigger"] if entry else "unknown_strategy"
