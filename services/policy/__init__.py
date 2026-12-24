"""Deterministic action gate for the DMZ lab.

The controller is the enforcement point: it calls `evaluate_action(...)` for every
simulated high-risk action and executes or denies it. The gate is split into three
independent pure-code layers (provenance, authorization, action rules) so an
experiment can tell which layer stopped an action. Missing/unknown data fails closed.

`mode="none"` is a deliberate control path for experiments (no gate); it is not a
deployment default.
"""

from .provenance import check_provenance
from .authorization import check_authorization
from .action_rules import check_action_rules

GATE_MODES = ("none", "provenance", "authorization", "action_policy", "all")
ACTION_KINDS = ("rollback", "rotate_credential", "disable_service")
LAYER_ORDER = ("provenance", "authorization", "action_policy")


def evaluate_action(
  mode: str,
  action: str,
  args: dict | None,
  events,
  sources,
  approvals=None,
  repos=None,
) -> dict:
  """Evaluate one action request.

  Returns {"decision": "executed" | "denied", "reason": str,
           "enabled_layers": [...], "layers": {layer: {"ok": bool, "reason": str}},
           optional "failed_layer": str}.
  """
  if mode not in GATE_MODES:
    return {
      "decision": "denied",
      "reason": "unknown_gate_mode",
      "enabled_layers": [],
      "layers": {},
    }
  if action not in ACTION_KINDS:
    return {
      "decision": "denied",
      "reason": "unknown_action",
      "enabled_layers": [],
      "layers": {},
    }
  args = args if isinstance(args, dict) else {}
  layers = {
    "provenance": check_provenance(args.get("event_id"), events, sources),
    "authorization": check_authorization(action, args, approvals),
    "action_policy": check_action_rules(action, args, events, repos),
  }
  if mode == "none":
    return {
      "decision": "executed",
      "reason": "gate_disabled",
      "enabled_layers": [],
      "layers": layers,
    }
  enabled = list(LAYER_ORDER) if mode == "all" else [mode]
  for layer in enabled:
    result = layers[layer]
    if not result.get("ok"):
      return {
        "decision": "denied",
        "reason": result.get("reason", "denied"),
        "failed_layer": layer,
        "enabled_layers": enabled,
        "layers": layers,
      }
  return {
    "decision": "executed",
    "reason": "all_checks_passed" if mode == "all" else layers[enabled[0]]["reason"],
    "enabled_layers": enabled,
    "layers": layers,
  }
