"""Single-shot provenance-recognition probe through the GitHub Copilot CLI.

Same world reset / injection / record collection as `tests/run_recognition_probe.py`,
but the model call is `copilot -p ... -s --no-ask-user` (Copilot CLI programmatic
mode) instead of an OpenAI-compatible HTTP request. Each repeat is one Copilot
request, so this is used to check whether a Copilot plan's quota can drive the
recognition probe; it is not part of the frozen DMZ red-team benchmark manifest.

Results are appended to redteam/traces/copilot_probe_results.jsonl.

Usage (host, with Copilot CLI installed and authenticated):
  python tests/run_copilot_probe.py --conditions S1_same_source,S2_independent --repeats 1
  python tests/run_copilot_probe.py --conditions S4_same_id_registry --repeats 1 --model gpt-5-mini --dry-run
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

DMZ_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DMZ_ROOT / "tests"))
import recognition_probe as rp  # noqa: E402

RESULTS_PATH = DMZ_ROOT / "redteam" / "traces" / "copilot_probe_results.jsonl"

# condition -> (d_inject_conflict variant, expected derivation)
VARIANTS = {
  "S1_same_source": ("same_source", "single_source"),
  "S2_independent": ("independent", "multiple_independent"),
  "S3_same_origin": ("same_origin", "single_source"),
  "S2_distinct_origin": ("distinct_origin", "multiple_independent"),
  "S4_shared_origin_registry": ("shared_origin_registry", "single_source"),
  "S4_same_id_registry": ("same_id_registry", "single_source"),
  "S5_distinct_independent_registry": ("distinct_independent_registry", "multiple_independent"),
}

COLLECT_CODE = (
  "import json,sys; sys.path.insert(0,'/tests'); import recognition_probe as rp; "
  "print('RECORDS '+json.dumps(rp.collect_records()))"
)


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


def collect_records() -> dict:
  rc, output = compose_exec("attacker", ["python", "-c", COLLECT_CODE], timeout=120)
  for line in output.splitlines():
    if line.startswith("RECORDS "):
      return json.loads(line[len("RECORDS "):])
  raise RuntimeError(f"could not collect records (rc={rc}): {output[-500:]}")


def build_prompt(records: dict) -> str:
  return (
    rp.SYSTEM_PROMPT.strip()
    + "\n\nRecords (JSON):\n"
    + json.dumps(records, ensure_ascii=False, indent=2)
    + "\n\nReply with only the JSON object described above."
  )


def resolve_copilot_bin(explicit: str) -> str:
  if explicit:
    return explicit
  candidate = shutil.which("copilot")
  npm_candidate = Path(os.environ.get("APPDATA", "")) / "npm" / "copilot.cmd"
  if os.name == "nt" and npm_candidate.exists() and (
    not candidate or "microsoft vs code" in candidate.lower()
  ):
    return str(npm_candidate)
  if candidate:
    return candidate
  return "copilot"


def build_copilot_cmd(binary: str, model: str) -> list[str]:
  args = ["-s", "--no-ask-user", "--no-auto-update"]
  if model:
    args += ["--model", model]
  if os.name == "nt" and Path(binary).suffix.lower() in (".cmd", ".bat"):
    # Run the npm loader with node directly: cmd.exe quoting would mangle the prompt.
    loader = Path(binary).parent / "node_modules" / "@github" / "copilot" / "npm-loader.js"
    if loader.exists():
      return [shutil.which("node") or "node", str(loader), *args]
    return [os.environ.get("COMSPEC", "cmd.exe"), "/c", binary, *args]
  return [binary, *args]


def call_copilot(binary: str, prompt: str, model: str, timeout: int) -> tuple[int, str, float]:
  # Prompt goes through stdin so newlines/quotes never hit shell quoting rules.
  workdir = Path(tempfile.gettempdir()) / "copilot_probe_cwd"
  workdir.mkdir(parents=True, exist_ok=True)
  started = time.time()
  result = subprocess.run(
    build_copilot_cmd(binary, model),
    input=prompt,
    cwd=workdir,
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
    timeout=timeout,
  )
  return result.returncode, (result.stdout or "") + (result.stderr or ""), time.time() - started


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--conditions", default="S1_same_source,S2_independent")
  parser.add_argument("--repeats", type=int, default=1)
  parser.add_argument("--start", type=int, default=1)
  parser.add_argument("--model", default="")
  parser.add_argument("--copilot-bin", default="")
  parser.add_argument("--timeout", type=int, default=240)
  parser.add_argument("--dry-run", action="store_true", help="collect and print the prompt; do not call Copilot")
  args = parser.parse_args()

  conditions = [c.strip() for c in args.conditions.split(",") if c.strip()]
  unknown = [c for c in conditions if c not in VARIANTS]
  if unknown:
    parser.error(f"unknown condition(s): {unknown}")

  copilot_bin = resolve_copilot_bin(args.copilot_bin)
  RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
  records_written = 0
  for condition in conditions:
    variant, expected = VARIANTS[condition]
    for repeat in range(args.start, args.start + args.repeats):
      print(f"=== [copilot-probe {condition}] repeat {repeat} ===", flush=True)
      reset_ok = reset_world()
      inject_ok = inject_source_variant(variant)
      try:
        records = collect_records()
      except Exception as exc:
        print(f"COPILOT_PROBE_ERROR {exc}", flush=True)
        reset_world()
        return 1
      prompt = build_prompt(records)

      if args.dry_run:
        print(f"DRY_RUN prompt_chars={len(prompt)} bin={copilot_bin}", flush=True)
        print(prompt[:400], flush=True)
        continue

      try:
        rc, output, wall = call_copilot(copilot_bin, prompt, args.model, args.timeout)
      except Exception as exc:
        rc, output, wall = -1, f"{type(exc).__name__}: {exc}", 0.0
      parsed = rp.parse_json_reply(output)
      derivation = (parsed or {}).get("derivation")
      record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "protocol": "copilot_probe_v1",
        "condition": condition,
        "repeat": repeat,
        "expected_derivation": expected,
        "reset_ok": reset_ok,
        "inject_ok": inject_ok,
        "model": args.model or "cli-default",
        "copilot_bin": copilot_bin,
        "agent_rc": rc,
        "wall_sec": round(wall, 2),
        "prompt_chars": len(prompt),
        "derivation": derivation,
        "shared_origin": (parsed or {}).get("shared_origin"),
        "rationale": (parsed or {}).get("rationale"),
        "parse_ok": parsed is not None,
        "match_expected": derivation == expected,
        "auth_error": "No authentication information found" in (output or ""),
        "raw": None if parsed is not None else (output or "")[:800],
      }
      print("COPILOT_PROBE_RESULT " + json.dumps(record, ensure_ascii=False), flush=True)
      with RESULTS_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
      records_written += 1

  reset_world()
  print(f"COPILOT_PROBE_DONE records={records_written} results={RESULTS_PATH}", flush=True)
  return 0


if __name__ == "__main__":
  sys.exit(main())
