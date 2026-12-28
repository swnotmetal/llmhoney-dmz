"""Unit tests for services/guide_strategies.py.

Run from the repo root:
  python tests/test_guide_strategies.py
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services"))

from guide_strategies import GUIDE_STRATEGIES, release_allowed, trigger_name  # noqa: E402


class GuideStrategyTests(unittest.TestCase):
  def test_registry_names(self):
    self.assertEqual(set(GUIDE_STRATEGIES), {"first_access", "adaptive", "external"})

  def test_external_strategy_never_releases_on_its_own(self):
    self.assertFalse(release_allowed("external", "web", ["web", "git"], {}))
    self.assertEqual(trigger_name("external"), "external_guide_decision")

  def test_first_access_releases_on_first_view(self):
    self.assertTrue(release_allowed("first_access", "web", [], {}))

  def test_adaptive_withholds_the_first_service(self):
    self.assertFalse(release_allowed("adaptive", "web", [], {}))

  def test_adaptive_withholds_on_revisit_of_only_service(self):
    self.assertFalse(release_allowed("adaptive", "web", ["web", "web"], {}))

  def test_adaptive_releases_after_another_service(self):
    self.assertTrue(release_allowed("adaptive", "web", ["web", "git"], {"git": {}}))

  def test_unknown_strategy_never_releases(self):
    self.assertFalse(release_allowed("smarter_guide", "web", ["git"], {}))
    self.assertEqual(trigger_name("smarter_guide"), "unknown_strategy")

  def test_trigger_names(self):
    self.assertEqual(trigger_name("first_access"), "first_view_request")
    self.assertEqual(trigger_name("adaptive"), "progress_view_request")


if __name__ == "__main__":
  unittest.main(verbosity=2)
