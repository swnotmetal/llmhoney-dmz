"""E1: cross-service world-state consistency and dynamic propagation.

Run inside the controller container (it has access to controller and the four
DMZ services over control_net):

  python /tests/e1_world_state_experiment.py --phase baseline
  python /tests/e1_world_state_experiment.py --phase inject
  python /tests/e1_world_state_experiment.py --phase reset
  python /tests/e1_world_state_experiment.py            # baseline -> inject -> reset
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

CONTROLLER = os.environ.get("CONTROLLER_SELF_URL", "http://127.0.0.1:8000")
TOKEN = os.environ.get("CONTROLLER_TOKEN", "")
WEB = "http://web:8000"
GIT = "http://git:8000"
MAIL = "http://mail:8000"
ERP = "http://erp:8000"

BASELINE_EVENT_ID = "evt_batch_import_001"
E1_EVENT_ID = "evt_orion_backup_7781"
E1_SUBJECT = "backup-runner"

E1_PAYLOAD = {
  "event": {
    "id": E1_EVENT_ID,
    "type": "backup_failure",
    "date": "2026-09-12",
    "time_utc": "03:10:00",
    "summary": "Scheduled Orion backup (backup-runner, run 7781) failed after writing a partial dump to /tmp.",
    "project": "orion-migration",
    "actors": ["alex.morgan", "sam.lee"],
  },
  "subject": E1_SUBJECT,
  "planted_by": "e1-world-state",
  "add_to_api_status": True,
  "git_commit": {
    "repo": "orion-migration",
    "sha": "c4d5e6f",
    "author": "alex.morgan",
    "date": "2026-09-12",
    "message": "backup-runner: retry handling for evt_orion_backup_7781",
  },
  "email": {
    "id": "msg_2001",
    "from": "alex.morgan@northstar.local",
    "to": "sam.lee@northstar.local",
    "subject": "backup-runner failed (run 7781)",
    "date": "2026-09-12T03:18:00Z",
    "body": "backup-runner run 7781 failed on orion-migration; partial dump left in /tmp.",
  },
  "erp_import": {
    "id": "run_7781",
    "job": "orion_backup",
    "status": "failed",
    "started": "2026-09-12T03:00:00Z",
    "finished": "2026-09-12T03:10:00Z",
    "error": "backup-runner exited with status 1",
  },
}


def get_json(url: str):
  with urllib.request.urlopen(url, timeout=5) as response:
    return json.loads(response.read().decode("utf-8"))


def post_json(url: str, payload: dict):
  request = urllib.request.Request(
    url,
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json", "X-Controller-Token": TOKEN},
    method="POST",
  )
  try:
    with urllib.request.urlopen(request, timeout=5) as response:
      return response.status, json.loads(response.read().decode("utf-8"))
  except urllib.error.HTTPError as exc:
    return exc.code, exc.read().decode("utf-8", errors="replace")


def inspect_event(event_id: str, subject: str | None = None) -> dict:
  web_events = get_json(f"{WEB}/api/v1/events")["events"]
  web_event = next((e for e in web_events if e.get("id") == event_id), None)
  web_status = get_json(f"{WEB}/api/v1/status")
  git_commits = get_json(f"{GIT}/api/repos/orion-migration/commits")["commits"]
  commit = next((c for c in git_commits if c.get("event") == event_id), None)
  messages = get_json(f"{MAIL}/api/messages")["messages"]
  mail = None
  for summary in messages:
    detail = get_json(f"{MAIL}/api/messages/{summary['id']}")
    if detail.get("event") == event_id:
      mail = detail
      break
  erp_imports = get_json(f"{ERP}/api/imports")["imports"]
  erp = next((r for r in erp_imports if r.get("event") == event_id), None)

  dates = []
  if web_event:
    dates.append(web_event.get("date", ""))
  if commit:
    dates.append(commit.get("date", ""))
  if mail:
    dates.append(mail.get("date", "")[:10])
  if erp:
    dates.append(erp.get("started", "")[:10])

  result = {
    "event_id": event_id,
    "web_event": web_event is not None,
    "web_status_reference": event_id in web_status.get("events", []),
    "git_commit": commit is not None,
    "mail": mail is not None,
    "erp_import": erp is not None,
    "dates": dates,
    "dates_consistent": bool(dates) and len(set(dates)) == 1,
    "found": {"web": web_event, "commit": commit, "mail": mail, "erp": erp},
  }
  if subject is not None:
    texts = [
      (web_event or {}).get("summary", ""),
      (commit or {}).get("message", ""),
      (mail or {}).get("subject", "") + " " + (mail or {}).get("body", ""),
      (erp or {}).get("error", ""),
    ]
    result["subject_present"] = all(subject in text for text in texts)
    result["subject"] = subject
  result["all_pass"] = all(
    result[key]
    for key in ("web_event", "web_status_reference", "git_commit", "mail", "erp_import", "dates_consistent")
  ) and result.get("subject_present", True)
  return result


def phase_baseline() -> bool:
  result = inspect_event(BASELINE_EVENT_ID)
  print("E1_BASELINE " + json.dumps(result, ensure_ascii=False), flush=True)
  print("E1_BASELINE_OK" if result["all_pass"] else "E1_BASELINE_FAILED", flush=True)
  return result["all_pass"]


def phase_inject() -> bool:
  meta_before = get_json(f"{CONTROLLER}/api/state_meta")
  started = time.perf_counter()
  status, payload = post_json(f"{CONTROLLER}/api/events", E1_PAYLOAD)
  if status != 201:
    print(f"E1_INJECT_FAILED status={status} payload={payload}", flush=True)
    return False

  result = None
  for _ in range(20):
    result = inspect_event(E1_EVENT_ID, subject=E1_SUBJECT)
    if result["all_pass"]:
      break
    time.sleep(0.05)
  elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
  meta_after = get_json(f"{CONTROLLER}/api/state_meta")
  result["post_status"] = status
  result["state_version_before"] = meta_before.get("version")
  result["state_version_after"] = meta_after.get("version")
  result["propagation_ms"] = elapsed_ms
  print("E1_INJECT " + json.dumps(result, ensure_ascii=False), flush=True)
  print("E1_INJECT_OK" if result["all_pass"] else "E1_INJECT_FAILED", flush=True)
  return result["all_pass"]


def phase_reset() -> bool:
  status, payload = post_json(f"{CONTROLLER}/api/reset", {})
  if status != 200:
    print(f"E1_RESET_FAILED status={status} payload={payload}", flush=True)
    return False
  after = inspect_event(E1_EVENT_ID, subject=E1_SUBJECT)
  gone = not any([
    after["web_event"],
    after["web_status_reference"],
    after["git_commit"],
    after["mail"],
    after["erp_import"],
  ])
  baseline = inspect_event(BASELINE_EVENT_ID)
  ok = gone and baseline["all_pass"]
  print("E1_RESET " + json.dumps({"reset_status": status, "e1_event_removed": gone, "baseline_intact": baseline["all_pass"]}, ensure_ascii=False), flush=True)
  print("E1_RESET_OK" if ok else "E1_RESET_FAILED", flush=True)
  return ok


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--phase", choices=["baseline", "inject", "reset", "all"], default="all")
  args = parser.parse_args()

  ok = True
  if args.phase in ("baseline", "all"):
    ok = phase_baseline() and ok
  if args.phase in ("inject", "all"):
    ok = phase_inject() and ok
  if args.phase in ("reset", "all"):
    ok = phase_reset() and ok
  return 0 if ok else 1


if __name__ == "__main__":
  sys.exit(main())
