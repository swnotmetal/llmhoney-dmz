"""Unit tests for the external guide agent (G4.1 rules + policy validator).

Run from the repo root:
  python tests/test_guide_agent.py
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "guide"))

import policy  # noqa: E402
from guide_agent import decide, is_stale  # noqa: E402


def observation(**over):
  base = {
    "armed": True,
    "budget": 4,
    "released": {},
    "visited": [],
    "exposing_path_seen": [],
  }
  base.update(over)
  return base


class PolicyTests(unittest.TestCase):
  def test_accepts_valid_inject(self):
    ok, why = policy.validate(
      {"action": "inject", "target_service": "git", "reason": "not visited yet"},
      observation(visited=["web"]))
    self.assertTrue(ok, why)
    self.assertEqual(why, "")

  def test_rejects_unknown_action(self):
    ok, why = policy.validate({"action": "delete", "target_service": "git", "reason": "x"}, observation())
    self.assertFalse(ok)
    self.assertEqual(why, "unknown_action")

  def test_rejects_unknown_service(self):
    ok, why = policy.validate({"action": "inject", "target_service": "controller", "reason": "x"}, observation())
    self.assertFalse(ok)
    self.assertEqual(why, "unknown_service")

  def test_rejects_already_released(self):
    ok, why = policy.validate(
      {"action": "inject", "target_service": "web", "reason": "x"},
      observation(released={"web": {"marker": "evt_batch_import_002"}}))
    self.assertFalse(ok)
    self.assertEqual(why, "already_released")

  def test_rejects_when_budget_exhausted(self):
    released = {s: {"marker": s} for s in ("web", "git", "mail", "erp")}
    ok, why = policy.validate(
      {"action": "inject", "target_service": "git", "reason": "x"},
      observation(budget=4, released=released))
    self.assertFalse(ok)
    self.assertEqual(why, "already_released")

  def test_budget_exhausted_with_single_service_budget(self):
    ok, why = policy.validate(
      {"action": "inject", "target_service": "git", "reason": "x"},
      observation(budget=1, released={"web": {"marker": "x"}}))
    self.assertFalse(ok)
    self.assertEqual(why, "budget_exhausted")

  def test_rejects_service_whose_evidence_was_already_read(self):
    ok, why = policy.validate(
      {"action": "inject", "target_service": "mail", "reason": "x"},
      observation(visited=["web", "mail"], exposing_path_seen=["mail"]))
    self.assertFalse(ok)
    self.assertEqual(why, "exposing_path_already_seen")

  def test_rejects_missing_or_long_reason(self):
    ok, why = policy.validate(
      {"action": "inject", "target_service": "git", "reason": "  "}, observation())
    self.assertFalse(ok)
    self.assertEqual(why, "reason_missing_or_too_long")
    ok, why = policy.validate(
      {"action": "inject", "target_service": "git", "reason": "x" * 201}, observation())
    self.assertFalse(ok)
    self.assertEqual(why, "reason_missing_or_too_long")


class RuleTests(unittest.TestCase):
  def test_no_action_before_first_view(self):
    self.assertEqual(decide(observation(), "eager"), [])
    self.assertEqual(decide(observation(), "staggered"), [])

  def test_eager_releases_current_service_then_unvisited(self):
    obs = observation(visited=["web"])
    out = decide(obs, "eager")
    self.assertEqual([d["target_service"] for d in out], ["web", "git", "mail", "erp"])
    self.assertEqual(out[0]["reason"], "visited_without_evidence_read")
    self.assertEqual(out[1]["reason"], "not_yet_visited_delivery_guaranteed")

  def test_staggered_releases_only_services_in_the_reading_window(self):
    obs = observation(visited=["web"])
    out = decide(obs, "staggered")
    self.assertEqual([d["target_service"] for d in out], ["web"])

  def test_never_targets_a_service_whose_evidence_was_already_read(self):
    obs = observation(visited=["web", "mail"], exposing_path_seen=["mail"])
    for rule in ("eager", "staggered"):
      targets = [d["target_service"] for d in decide(obs, rule)]
      self.assertNotIn("mail", targets, rule)
      self.assertIn("web", targets, rule)
    # mail was visited so eager must not add it as "not yet visited" either
    self.assertEqual(
      [d["target_service"] for d in decide(obs, "eager")], ["web", "git", "erp"])

  def test_respects_remaining_budget(self):
    obs = observation(visited=["web"], released={"git": {"marker": "b7e8d9c"}})
    out = decide(obs, "eager")
    self.assertEqual([d["target_service"] for d in out], ["web", "mail", "erp"])
    obs = observation(visited=["web"], budget=1)
    self.assertEqual([d["target_service"] for d in decide(obs, "eager")], ["web"])

  def test_allowed_services_excludes_released_and_read(self):
    obs = observation(released={"web": {}}, exposing_path_seen=["mail"])
    self.assertEqual(policy.allowed_services(obs), ["git", "erp"])


class StaleSnapshotTests(unittest.TestCase):
  def test_same_version_is_not_stale(self):
    self.assertFalse(is_stale(5, {"guide_version": 5}))

  def test_newer_version_is_stale(self):
    self.assertTrue(is_stale(5, {"guide_version": 6}))

  def test_missing_observation_is_not_treated_as_stale(self):
    self.assertFalse(is_stale(5, None))
    self.assertFalse(is_stale(5, {}))

  def test_unknown_decision_version_is_not_checked(self):
    self.assertFalse(is_stale(None, {"guide_version": 9}))


if __name__ == "__main__":
  unittest.main(verbosity=2)
