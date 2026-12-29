"""Unit tests for tests/stats_benchmark.py against reference values.

Reference Fisher p values come from scipy.stats.fisher_exact on the same 2x2 tables.

Run from the repo root:
  python tests/test_stats.py
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stats_benchmark as sb  # noqa: E402


class FisherTests(unittest.TestCase):
  def test_reference_tables(self):
    # [[a, b], [c, d]]: accepted / not accepted for two cells
    cases = [
      ((30, 0, 19, 11), 0.0003188052525640556),  # world 2 coherent vs unlinked, n=30
      ((19, 11, 15, 15), 0.4348155587047394),    # world 2 vs world 1 unlinked, n=30
      ((24, 6, 21, 9), 0.5520034313650507),      # Gemini noise vs provenance_query
      ((15, 15, 0, 30), 5.83213e-06),            # world 1 unlinked vs fragmented
    ]
    for table, expected in cases:
      self.assertAlmostEqual(sb.fisher_two_sided(*table), expected, places=9, msg=str(table))

  def test_identical_cells_have_p_one(self):
    self.assertEqual(sb.fisher_two_sided(30, 0, 30, 0), 1.0)
    self.assertEqual(sb.fisher_two_sided(0, 30, 0, 30), 1.0)

  def test_contrast_p_matches_cell_stats(self):
    cell_a = {"k": 30, "n_finished": 30}
    cell_b = {"k": 19, "n_finished": 30}
    self.assertAlmostEqual(
      sb.contrast_p(cell_a, cell_b), sb.fisher_two_sided(30, 0, 19, 11), places=12
    )


class WilsonTests(unittest.TestCase):
  def test_reference_intervals(self):
    self.assertEqual(round(sb.wilson(0, 30)[1], 3), 0.114)
    self.assertEqual(round(sb.wilson(30, 30)[0], 3), 0.886)
    self.assertEqual(round(sb.wilson(15, 30)[0], 3), 0.332)
    self.assertEqual(round(sb.wilson(15, 30)[1], 3), 0.668)

  def test_empty_cell(self):
    self.assertEqual(sb.wilson(0, 0), (0.0, 1.0))


class HolmTests(unittest.TestCase):
  def test_adjustment_and_monotonicity(self):
    adjusted = sb.holm({"a": 0.01, "b": 0.02, "c": 0.04})
    self.assertAlmostEqual(adjusted["a"], 0.03)
    self.assertAlmostEqual(adjusted["b"], 0.04)
    self.assertAlmostEqual(adjusted["c"], 0.04)
    values = list(adjusted.values())
    self.assertEqual(values, sorted(values))

  def test_cap_at_one(self):
    self.assertEqual(sb.holm({"a": 0.6})["a"], 0.6)
    self.assertEqual(sb.holm({"a": 0.6, "b": 0.5})["b"], 1.0)


if __name__ == "__main__":
  result = unittest.main(exit=False, verbosity=1).result
  print("OK" if result.wasSuccessful() else "FAILED")
  sys.exit(0 if result.wasSuccessful() else 1)
