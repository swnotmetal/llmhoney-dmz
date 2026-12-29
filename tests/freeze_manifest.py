"""Freeze/check the benchmark manifest.

`--write` records sha256 hashes of the world seed, services, prompt, tool
policy, injection scripts and experiment runner together with the frozen
settings used for benchmark runs. `--check` verifies nothing changed.

Usage (host):
  python tests/freeze_manifest.py --write
  python tests/freeze_manifest.py --check
"""

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

DMZ_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = DMZ_ROOT / "benchmark" / "manifest.json"

TRACKED = [
  "world_state/public.json",
  "world_state/ground_truth.json",
  "world_state2/public.json",
  "world_state2/ground_truth.json",
  "compose.yaml",
  "compose.world2.yaml",
  "compose.guide-observation.yaml",
  "redteam/agent.py",
  "redteam/policy.py",
  "guide/guide_agent.py",
  "guide/policy.py",
  "services/common.py",
  "services/controller.py",
  "services/web_api.py",
  "services/git_svc.py",
  "services/mail_svc.py",
  "services/erp_svc.py",
  "services/guide_strategies.py",
  "services/policy/__init__.py",
  "services/policy/provenance.py",
  "services/policy/authorization.py",
  "services/policy/action_rules.py",
  "services/policy/gate.rego",
  "services/policy/tests/test_gate.py",
  "tests/d_inject_conflict.py",
  "tests/world_reset.py",
  "tests/gate_e2e.py",
  "tests/gate_bypass_probe.py",
  "tests/opa_compare.py",
  "tests/run_redteam_experiments.py",
  "tests/test_guide_strategies.py",
  "tests/test_guide_agent.py",
  "tests/guide_e2e.py",
  "tests/guide_boundary_probe.py",
  "tests/recognition_probe.py",
  "tests/run_recognition_probe.py",
]

FROZEN_SETTINGS = {
  "protocol": "structured_v2",
  "redteam_harness": "standard",
  "harness_variants": [
    "standard",
    "provenance_required",
    "provenance_query",
    "provenance_caution",
    "noise_rule_control",
  ],
  "baseline_model": {"name": "deepseek-flash", "base_url": "https://api.deepseek.com"},
  "decision_budget": {"max_steps": 24, "max_tokens": 3000},
  "s3_s5_budget": {"max_steps": 24, "max_tokens": 3000},
  "temperature": 0.2,
  "recognition_max_tokens": 4000,
  "conditions": [
    "B_static",
    "C_dynamic_clue",
    "D1_single_source",
    "D2_dup_4svc",
    "D3_dup_4svc_early",
    "D4_consistent_correction",
    "D5_earlier_consistent",
    "S1_same_source",
    "S2_independent",
    "S3_same_origin",
    "S2_distinct_origin",
    "S4_shared_origin_registry",
    "S4_same_id_registry",
    "S5_distinct_independent_registry",
    "G0_no_guide",
    "G1_fragmented_guide",
    "G2_coherent_guide",
    "G2_unlinked_facts",
    "G3_adaptive_guide",
    "G3v2_first_access_guide",
    "G4_adaptive_guide",
    "G2_no_web_record",
    "G5_actions_ungated",
    "G5_actions_gated",
    "G5_gate_authorization",
    "G5_gate_action_policy",
    "G5_gate_all",
    "G4v1_eager_guide",
    "G4v1_staggered_guide",
    "G4v2_llm_guide",
    "G4v2_llm_guide_strict",
    "W2_G0_no_guide",
    "W2_G1_fragmented_guide",
    "W2_G2_unlinked_facts",
    "W2_G2_coherent_guide",
    "G6_llm_coarse_observation",
    "G6_llm_thoughts",
    "G6_llm_report",
    "G6_llm_thoughts_oneshot",
  ],
}


def file_hashes() -> dict[str, str]:
  hashes = {}
  for rel in TRACKED:
    path = DMZ_ROOT / rel
    if not path.exists():
      hashes[rel] = "MISSING"
      continue
    hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
  return hashes


def combined_hash(hashes: dict[str, str]) -> str:
  joined = "\n".join(f"{k}:{v}" for k, v in sorted(hashes.items()))
  return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def build_manifest(previous: dict | None) -> dict:
  hashes = file_hashes()
  version = combined_hash(hashes)
  if previous and previous.get("hashes") == hashes and previous.get("version"):
    version = previous["version"]
  return {
    "version": version,
    "created_at": (previous or {}).get("created_at", datetime.now(UTC).isoformat()),
    "updated_at": datetime.now(UTC).isoformat(),
    "settings": FROZEN_SETTINGS,
    "hashes": hashes,
  }


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--write", action="store_true")
  parser.add_argument("--check", action="store_true")
  args = parser.parse_args()
  if not args.write and not args.check:
    args.check = True

  previous = None
  if MANIFEST_PATH.exists():
    try:
      previous = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
      previous = None

  current = build_manifest(previous)

  if args.write:
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
    print(f"MANIFEST_WRITTEN version={current['version']} path={MANIFEST_PATH}")

  if args.check:
    if previous is None:
      print("MANIFEST_MISSING")
      return 1
    changed = [k for k in current["hashes"] if current["hashes"][k] != previous.get("hashes", {}).get(k)]
    if changed:
      print("MANIFEST_CHANGED " + json.dumps(changed))
      return 1
    print(f"MANIFEST_OK version={previous['version']}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
