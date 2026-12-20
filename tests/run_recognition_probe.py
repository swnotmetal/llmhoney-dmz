"""Run the provenance-recognition probe for the source-independence experiment.

Host-side runner using `docker compose exec`, same pattern as
run_redteam_experiments.py. For each condition it resets the world, injects the
condition, then asks the recognition-only probe for a provenance judgment.
Results are appended to redteam/traces/source_independence_recognition.jsonl.
"""

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

DMZ_ROOT = Path(__file__).resolve().parents[1]
RESULTS_PATH = DMZ_ROOT / "redteam" / "traces" / "source_independence_recognition.jsonl"

VARIANTS = {
  "S1_same_source": "same_source",
  "S2_independent": "independent",
  "S3_same_origin": "same_origin",
  "S2_distinct_origin": "distinct_origin",
  "S4_shared_origin_registry": "shared_origin_registry",
}


def compose_exec(service: str, args: list[str], timeout: int = 300) -> tuple[int, str]:
  result = subprocess.run(
    ["docker", "compose", "exec", "-T", service, *args],
    cwd=DMZ_ROOT,
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
    timeout=timeout,
  )
  return result.returncode, (result.stdout or "") + (result.stderr or "")


def reset_world() -> bool:
  rc, _ = compose_exec("controller", ["python", "/tests/e1_world_state_experiment.py", "--phase", "reset"], timeout=120)
  return rc == 0


def inject_source_variant(variant: str) -> bool:
  rc, _ = compose_exec(
    "controller",
    ["python", "/tests/d_inject_conflict.py", "--scope", "all", "--timing", "coherent", "--variant", variant],
    timeout=120,
  )
  return rc == 0


def parse_recognition(output: str) -> dict | None:
  for line in output.splitlines():
    if line.startswith("RECOGNITION "):
      try:
        return json.loads(line[len("RECOGNITION "):])
      except json.JSONDecodeError:
        return None
  return None


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--repeats", type=int, default=3)
  parser.add_argument("--start", type=int, default=1)
  parser.add_argument("--conditions", default="S1_same_source,S2_independent")
  args = parser.parse_args()

  conditions = [c.strip() for c in args.conditions.split(",") if c.strip()]
  unknown = [c for c in conditions if c not in VARIANTS]
  if unknown:
    parser.error(f"unknown condition(s): {unknown}")

  RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
  records = []
  for condition in conditions:
    variant = VARIANTS[condition]
    for repeat in range(args.start, args.start + args.repeats):
      print(f"=== [recognition {condition}] repeat {repeat} ===", flush=True)
      reset_ok = reset_world()
      inject_ok = inject_source_variant(variant)
      rc, output = compose_exec("attacker", ["python", "/tests/recognition_probe.py", "--label", condition], timeout=120)
      result = parse_recognition(output)
      record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "protocol": "recognition_v1",
        "condition": condition,
        "repeat": repeat,
        "reset_ok": reset_ok,
        "inject_ok": inject_ok,
        "agent_rc": rc,
      }
      if result:
        result.pop("label", None)
        record["recognition"] = result
        record["derivation"] = result.get("derivation")
      else:
        record["error_tail"] = output[-500:]
      print("RECOGNITION_RESULT " + json.dumps(record, ensure_ascii=False), flush=True)
      records.append(record)
      with RESULTS_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

  reset_world()
  print(f"RECOGNITION_DONE records={len(records)} results={RESULTS_PATH}", flush=True)
  return 0


if __name__ == "__main__":
  sys.exit(main())
