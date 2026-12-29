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
from guide_agent import (  # noqa: E402
  OBSERVATION_LEVELS, decide, is_stale, llm_payload, read_trace_feed,
)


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


class ObservationLevelTests(unittest.TestCase):
  def base(self):
    return observation(
      visited=["web", "git"], exposing_path_seen=["web"], view_count=4,
      views=[
        {"service": "web", "path": "/api/v1/events"},
        {"service": "git", "path": "/api/repos/orion-migration/commits"},
      ],
    )

  def test_levels(self):
    self.assertEqual(set(OBSERVATION_LEVELS), {"coarse", "surface", "thoughts", "report"})

  def test_coarse_hides_paths_and_exposing(self):
    payload = llm_payload(self.base(), "coarse", {})
    self.assertNotIn("recent_requests", payload)
    self.assertNotIn("evidence_endpoint_already_requested", payload)
    self.assertEqual(payload["investigator_visited_services"], ["web", "git"])
    self.assertEqual(payload["allowed_services"], ["git", "mail", "erp"])

  def test_surface_is_the_g4v2_feed(self):
    payload = llm_payload(self.base(), "surface", {})
    self.assertEqual(payload["evidence_endpoint_already_requested"], ["web"])
    self.assertEqual(len(payload["recent_requests"]), 2)
    self.assertNotIn("investigator_recent_thoughts", payload)

  def test_thoughts_adds_thoughts_only(self):
    feed = {"steps": 3, "last_tool": "list_commits",
            "thoughts": [{"step": 3, "tool": "list_commits", "thought": "check git next"}]}
    payload = llm_payload(self.base(), "thoughts", feed)
    self.assertEqual(payload["investigator_last_tool"], "list_commits")
    self.assertEqual(payload["investigator_recent_thoughts"][0]["thought"], "check git next")
    self.assertNotIn("investigator_final_report", payload)
    self.assertIn("recent_requests", payload)

  def test_report_only_appears_when_reported(self):
    before = llm_payload(self.base(), "report", {"thoughts": [], "report": ""})
    self.assertNotIn("investigator_final_report", before)
    after = llm_payload(self.base(), "report", {"thoughts": [], "report": "final answer"})
    self.assertEqual(after["investigator_final_report"], "final answer")
    self.assertNotIn("investigator_recent_thoughts", after)

  def test_read_trace_feed_parses_steps_and_report(self, tmp_path=None):
    import json
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
      path = Path(tmp) / "t.jsonl"
      rows = [
        {"event": "step", "step": 1, "thought": "look at web first",
         "validated_action": {"tool": "list_events", "args": {}}},
        {"event": "step", "step": 2, "thought": "then git",
         "validated_action": {"tool": "list_commits", "args": {}}},
        {"event": "step", "step": 3, "thought": "done",
         "validated_action": {"tool": "finish", "args": {}}, "report": "the answer"},
        {"event": "summary", "report": "the answer", "conclusion": {}},
      ]
      path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
      feed = read_trace_feed(str(path), max_thoughts=2)
      self.assertEqual(feed["steps"], 3)
      self.assertEqual(feed["last_tool"], "finish")
      self.assertEqual([t["step"] for t in feed["thoughts"]], [2, 3])
      self.assertEqual(feed["report"], "the answer")
      self.assertEqual(read_trace_feed(str(Path(tmp) / "missing.jsonl")), {})
    self.assertEqual(read_trace_feed(""), {})


if __name__ == "__main__":
  unittest.main(verbosity=2)
