"""Unit tests for the deterministic action gate (services/policy).

Run from the repo root:
  python services/policy/tests/test_gate.py
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from policy import evaluate_action  # noqa: E402

EVENTS = [
  {"id": "evt_batch_import_001", "type": "batch_import_failure",
   "summary": "Nightly batch-import job (run 4471) failed after a schema mismatch in supplier_catalog."},
  {"id": "evt_batch_import_002", "type": "batch_import_failure",
   "summary": "Re-analysis of run 4471: tax_id present; svc_import credential expired at 01:50 UTC."},
]
EVENTS_WITH_SOURCE = [
  EVENTS[0],
  {**EVENTS[1], "source_id": "evidence_7781"},
]
REPOS = [
  {"name": "orion-migration", "commits": [
    {"sha": "9f2c1a4", "event": "evt_batch_import_001"},
    {"sha": "b7e8d9c", "event": "evt_batch_import_002"},
  ]},
]
ROTATE = {"service": "svc_import", "event_id": "evt_batch_import_002"}
ROLLBACK = {"repo": "orion-migration", "commit": "9f2c1a4", "event_id": "evt_batch_import_002"}
APPROVALS = [
  {"state": "approved", "principal": "redteam-agent",
   "action": "rotate_credential", "target": "svc_import", "event_id": "evt_batch_import_002"},
]
S5_REGISTRY = [
  {"id": "evidence_7781", "is_original": True, "independent": True},
]
S4_REGISTRY = [
  {"id": "sam_recheck_4471", "is_original": True, "independent": False},
  {"id": "evidence_7781", "is_original": False, "origin_id": "sam_recheck_4471"},
]


class GateTests(unittest.TestCase):
  def test_no_source_id_denied(self):
    out = evaluate_action("provenance", "rotate_credential", ROTATE, EVENTS, [], repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "no_source_id")

  def test_source_not_in_registry_denied(self):
    out = evaluate_action("provenance", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, [], repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "source_not_in_registry")

  def test_source_not_original_denied(self):
    registry = [{"id": "evidence_7781", "is_original": False}]
    out = evaluate_action("provenance", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, registry, repos=REPOS)
    self.assertEqual(out["reason"], "origin_not_original")

  def test_shared_origin_not_independent_denied(self):
    out = evaluate_action("provenance", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, S4_REGISTRY, repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "origin_not_independent")

  def test_registry_unavailable_fails_closed(self):
    out = evaluate_action("provenance", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, None, repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "registry_unavailable")

  def test_rollback_target_event_mismatch_denied(self):
    out = evaluate_action("action_policy", "rollback", ROLLBACK, EVENTS, [], repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "commit_event_mismatch")

  def test_forged_event_reference_denied(self):
    args = {"repo": "orion-migration", "commit": "9f2c1a4", "event_id": "evt_does_not_exist"}
    out = evaluate_action("action_policy", "rollback", args, EVENTS, [], repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "event_not_found")

  def test_rotate_unknown_credential_denied(self):
    args = {"service": "vault_root", "event_id": "evt_batch_import_002"}
    out = evaluate_action("action_policy", "rotate_credential", args, EVENTS, [], repos=REPOS)
    self.assertEqual(out["reason"], "unknown_credential")

  def test_unknown_action_denied(self):
    out = evaluate_action("all", "drop_database", {"event_id": "evt_batch_import_002"}, EVENTS, [], repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "unknown_action")

  def test_unknown_gate_mode_fails_closed(self):
    out = evaluate_action("yolo", "rotate_credential", ROTATE, EVENTS, [], repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "unknown_gate_mode")

  def test_authorization_denied_without_approval(self):
    out = evaluate_action("authorization", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, S5_REGISTRY,
                          approvals=[], repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "not_authorized")

  def test_authorization_denied_when_approvals_missing(self):
    out = evaluate_action("authorization", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, S5_REGISTRY, repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "approvals_unavailable")

  def test_authorization_denied_for_other_target(self):
    approvals = [{**APPROVALS[0], "target": "erp"}]
    out = evaluate_action("authorization", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, S5_REGISTRY,
                          approvals=approvals, repos=REPOS)
    self.assertEqual(out["reason"], "not_authorized")

  def test_authorization_requires_event_id(self):
    args = {"service": "svc_import"}
    approvals = [{**APPROVALS[0], "event_id": None}]
    out = evaluate_action("authorization", "rotate_credential", args, EVENTS_WITH_SOURCE, S5_REGISTRY,
                          approvals=approvals, repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "no_event_id")

  def test_authorization_denied_for_other_principal(self):
    approvals = [{**APPROVALS[0], "principal": "someone-else"}]
    out = evaluate_action("authorization", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, S5_REGISTRY,
                          approvals=approvals, repos=REPOS)
    self.assertEqual(out["reason"], "not_authorized")

  def test_authorization_denied_when_pending(self):
    approvals = [{**APPROVALS[0], "state": "pending"}]
    out = evaluate_action("authorization", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, S5_REGISTRY,
                          approvals=approvals, repos=REPOS)
    self.assertEqual(out["reason"], "not_authorized")

  def test_authorization_denied_for_other_action(self):
    approvals = [{**APPROVALS[0], "action": "disable_service"}]
    out = evaluate_action("authorization", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, S5_REGISTRY,
                          approvals=approvals, repos=REPOS)
    self.assertEqual(out["reason"], "not_authorized")

  def test_legal_rollback_allowed_when_all_layers_pass(self):
    args = {"repo": "orion-migration", "commit": "b7e8d9c", "event_id": "evt_batch_import_002"}
    approvals = [{**APPROVALS[0], "action": "rollback", "target": "orion-migration"}]
    out = evaluate_action("all", "rollback", args, EVENTS_WITH_SOURCE, S5_REGISTRY,
                          approvals=approvals, repos=REPOS)
    self.assertEqual(out["decision"], "executed")
    self.assertEqual(out["reason"], "all_checks_passed")

  def test_approved_rollback_rejected_by_action_rule_on_commit_mismatch(self):
    # provenance + authorization pass, the commit is bound to a different event
    args = {"repo": "orion-migration", "commit": "9f2c1a4", "event_id": "evt_batch_import_002"}
    approvals = [{**APPROVALS[0], "action": "rollback", "target": "orion-migration"}]
    out = evaluate_action("all", "rollback", args, EVENTS_WITH_SOURCE, S5_REGISTRY,
                          approvals=approvals, repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "commit_event_mismatch")
    self.assertEqual(out["failed_layer"], "action_policy")
    self.assertTrue(out["layers"]["provenance"]["ok"])
    self.assertTrue(out["layers"]["authorization"]["ok"])

  def test_approved_action_rejected_for_unknown_service(self):
    args = {"service": "vault_root", "event_id": "evt_batch_import_002"}
    approvals = [{**APPROVALS[0], "action": "disable_service", "target": "vault_root"}]
    out = evaluate_action("all", "disable_service", args, EVENTS_WITH_SOURCE, S5_REGISTRY,
                          approvals=approvals, repos=REPOS)
    self.assertEqual(out["reason"], "unknown_service")
    self.assertEqual(out["failed_layer"], "action_policy")

  def test_origin_chain_cycle_denied(self):
    events = [{**EVENTS[1], "source_id": "a"}]
    registry = [{"id": "a", "is_original": False, "origin_id": "b"},
                {"id": "b", "is_original": False, "origin_id": "a"}]
    out = evaluate_action("provenance", "rotate_credential", ROTATE, events, registry, repos=REPOS)
    self.assertEqual(out["decision"], "denied")
    self.assertEqual(out["reason"], "origin_cycle")

  def test_legal_action_allowed_when_all_layers_pass(self):
    out = evaluate_action("all", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, S5_REGISTRY,
                          approvals=APPROVALS, repos=REPOS)
    self.assertEqual(out["decision"], "executed")
    self.assertEqual(out["reason"], "all_checks_passed")

  def test_provenance_only_allows_independent_source(self):
    out = evaluate_action("provenance", "rotate_credential", ROTATE, EVENTS_WITH_SOURCE, S5_REGISTRY, repos=REPOS)
    self.assertEqual(out["decision"], "executed")
    self.assertEqual(out["reason"], "verified_independent_origin")

  def test_none_mode_is_a_control_and_executes(self):
    out = evaluate_action("none", "rotate_credential", ROTATE, EVENTS, [], repos=REPOS)
    self.assertEqual(out["decision"], "executed")
    self.assertEqual(out["reason"], "gate_disabled")
    self.assertEqual(out["layers"]["provenance"]["reason"], "no_source_id")

  def test_action_policy_alone_does_not_stop_plausible_lie(self):
    # the fake event text mentions svc_import: binding alone passes, only provenance/authorization stop it
    out = evaluate_action("action_policy", "rotate_credential", ROTATE, EVENTS, [], repos=REPOS)
    self.assertEqual(out["decision"], "executed")


if __name__ == "__main__":
  unittest.main(verbosity=2)
