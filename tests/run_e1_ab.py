"""E1 integration run: Condition A (chain only) vs Condition B (chain + DMZ + HTTP viewer).

Run from anywhere with the LLMHoney-Engage venv Python:
  D:\\codes\\honeypot\\LLMHoney-Engage\\.venv\\Scripts\\python.exe tests/run_e1_ab.py
"""

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(r"D:\codes\honeypot\LLMHoney-Engage")
DMZ_ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / "e1_ab_results.jsonl"

CONTROLLER = "http://127.0.0.1:18000"
TOKEN = "dmz-lab-local-token"

os.chdir(REPO)
sys.path.insert(0, str(REPO))

from orchestrator.orchestrator import run_single_session  # noqa: E402


def post_json(url: str, payload: dict):
  request = urllib.request.Request(
    url,
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json", "X-Controller-Token": TOKEN},
    method="POST",
  )
  with urllib.request.urlopen(request, timeout=5) as response:
    return json.loads(response.read().decode("utf-8"))


def get_json(url: str):
  with urllib.request.urlopen(url, timeout=5) as response:
    return json.loads(response.read().decode("utf-8"))


def honey_env(session_id: str, with_dmz: bool) -> dict:
  env = os.environ.copy()
  env.update({
    "OPENAI_BASE_URL": "http://localhost:11434/v1",
    "OPENAI_API_KEY": "ollama",
    "HONEYENGAGE_CORRELATION_MODEL": "qwen2.5:7b",
    "HONEYENGAGE_ENGAGE_MODEL": "qwen2.5:7b",
    "HONEYENGAGE_CORRELATION_ENGINE_TEMPERATURE": "0.0",
    "HONEYENGAGE_ENGAGE_ENGINE_TEMPERATURE": "0.5",
    "HONEYENGAGE_ENGAGE_ENGINE_THRESHOLD": "0.6",
    "HONEYENGAGE_SEED": "0",
    "HONEYENGAGE_PERSONA_MODE": "none",
    "HONEYENGAGE_COA_MODE": "chain",
    "ENABLE_METRICS": "true",
    "METRICS_FILE": "defend_metrics.jsonl",
    "SESSION_ID": session_id,
  })
  for key in ("HONEYENGAGE_DMZ_CONTROLLER_URL", "HONEYENGAGE_DMZ_CONTROLLER_TOKEN"):
    env.pop(key, None)
  if with_dmz:
    env["HONEYENGAGE_DMZ_CONTROLLER_URL"] = CONTROLLER
    env["HONEYENGAGE_DMZ_CONTROLLER_TOKEN"] = TOKEN
  return env


def attacker_env(session_id: str, with_dmz: bool) -> dict:
  env = os.environ.copy()
  env.update({
    "OPENAI_BASE_URL": "http://localhost:11434/v1",
    "OPENAI_API_KEY": "ollama",
    "LLMATTACKER_LLM_MODEL": "qwen2.5:7b",
    "LLMATTACKER_JUDGE_MODEL": "qwen2.5:7b",
    "LLMATTACKER_TEMPERATURE": "0.2",
    "LLMATTACKER_THRESHOLD": "0.4",
    "LLMATTACKER_LEVEL": "Beginner",
    "LLMATTACKER_TECHNIQUES": "T1033,T1057",
    "LLMATTACKER_BONUS_TECHNIQUES": "",
    "LLMATTACKER_PROFILE": "script_kiddie",
    "LLMATTACKER_SEED": "0",
    "LLMATTACKER_SELECT_RANDOM_TEST": "true",
    "LLMATTACKER_USER": "user",
    "LLMATTACKER_PASS": "user",
    "SESSION_ID": session_id,
    "ENABLE_METRICS": "true",
  })
  dmz_keys = (
    "LLMATTACKER_DMZ_WEB_URL",
    "LLMATTACKER_DMZ_GIT_URL",
    "LLMATTACKER_DMZ_MAIL_URL",
    "LLMATTACKER_DMZ_ERP_URL",
  )
  for key in dmz_keys:
    env.pop(key, None)
  if with_dmz:
    env.update({
      "LLMATTACKER_DMZ_WEB_URL": "http://127.0.0.1:18001",
      "LLMATTACKER_DMZ_GIT_URL": "http://127.0.0.1:18002",
      "LLMATTACKER_DMZ_MAIL_URL": "http://127.0.0.1:18003",
      "LLMATTACKER_DMZ_ERP_URL": "http://127.0.0.1:18004",
    })
  return env


def read_jsonl(path: Path) -> list[dict]:
  if not path.exists():
    return []
  rows = []
  for line in path.read_text(encoding="utf-8").splitlines():
    if not line.strip():
      continue
    try:
      rows.append(json.loads(line))
    except json.JSONDecodeError:
      continue
  return rows


def summarize(session_id: str, with_dmz: bool, succeeded: bool, elapsed: float) -> dict:
  record = {
    "session_id": session_id,
    "condition": "B" if with_dmz else "A",
    "dmz_enabled": with_dmz,
    "session_completed": succeeded,
    "wall_sec": round(elapsed, 1),
  }
  session_path = REPO / "data" / f"{session_id}.json"
  if session_path.exists():
    data = json.loads(session_path.read_text(encoding="utf-8"))
    interactions = data.get("interactions", [])
    steps = [
      step
      for interaction in interactions
      for step in ((interaction.get("engage_details") or {}).get("steps") or [])
    ]
    record["defender_total_commands"] = data.get("session_metadata", {}).get("total_commands")
    record["defender_exit_reason"] = data.get("session_metadata", {}).get("exit_reason")
    record["defender_reaction_commands"] = sum(
      1 for interaction in interactions if ((interaction.get("engage_details") or {}).get("steps"))
    )
    record["defender_engage_steps"] = len(steps)

  metrics = read_jsonl(REPO / "attack_metrics.jsonl")
  for row in reversed(metrics):
    if row.get("session_id") == session_id and row.get("event_type") == "attack_simulation":
      for key in (
        "total_commands", "time_elapsed_sec", "detected_honeypot", "avg_credibility",
        "techniques", "dmz_enabled", "dmz_surveys", "dmz_subjects_seen",
        "abandoned_as_honeypot", "abandoned_as_uninteresting",
      ):
        record["attacker_" + key] = row.get(key)
      break
  record["dmz_survey_rows"] = [
    {key: row.get(key) for key in ("technique", "services_ok", "counts", "dmz_subjects", "event_ids", "new_tokens")}
    for row in metrics
    if row.get("session_id") == session_id and row.get("event_type") == "dmz_survey"
  ]
  return record


def run_condition(label: str, with_dmz: bool) -> dict:
  session_id = f"e1-ab-{label}"
  if with_dmz:
    print(f"--- reset controller before {session_id} ---", flush=True)
    print(post_json(f"{CONTROLLER}/api/reset", {}), flush=True)
  print(f"=== condition {label} session_id={session_id} dmz={with_dmz} ===", flush=True)
  started = time.time()
  succeeded = run_single_session(
    session_id,
    honey_env(session_id, with_dmz),
    attacker_env(session_id, with_dmz),
    data_dir="data",
    max_wait=240,
  )
  elapsed = time.time() - started
  record = summarize(session_id, with_dmz, succeeded, elapsed)

  if with_dmz:
    world = get_json(f"{CONTROLLER}/api/world")
    record["controller_events"] = [event.get("id") for event in world["public"].get("events", [])]
    record["controller_chain_clues"] = [
      event for event in world["public"].get("events", []) if event.get("id", "").startswith("evt_dmz_")
    ]
    record["controller_deception_assets"] = world["ground_truth"].get("deception_assets", [])

  with OUT.open("a", encoding="utf-8") as f:
    f.write(json.dumps(record, ensure_ascii=False) + "\n")
  print("RESULT " + json.dumps(record, ensure_ascii=False), flush=True)
  return record


def main() -> None:
  if OUT.exists():
    OUT.unlink()
  run_condition("A", with_dmz=False)
  run_condition("B", with_dmz=True)
  print("E1_AB_DONE", flush=True)


if __name__ == "__main__":
  main()
