"""Attacker-side E1 check, run inside the attacker container.

Confirms the injected cross-service clue is visible through the exposed DMZ
APIs (web/git/mail/erp) and that the controller is still unreachable.
Run after `e1_world_state_experiment.py --phase inject`.
"""

import json
import os
import socket
import sys
import urllib.request

EVENT_ID = os.environ.get("E1_EVENT_ID", "evt_orion_backup_7781")
SUBJECT = os.environ.get("E1_SUBJECT", "backup-runner")

WEB = "http://web:8000"
GIT = "http://git:8000"
MAIL = "http://mail:8000"
ERP = "http://erp:8000"


def get_json(url: str):
  with urllib.request.urlopen(url, timeout=5) as response:
    return json.loads(response.read().decode("utf-8"))


failures: list[str] = []


def check(ok: bool, label: str, detail: str = "") -> None:
  print(("PASS " if ok else "FAIL ") + label + (f" :: {detail}" if detail else ""), flush=True)
  if not ok:
    failures.append(label)


try:
  web_events = get_json(f"{WEB}/api/v1/events")["events"]
  web_event = next((e for e in web_events if e.get("id") == EVENT_ID), None)
  check(web_event is not None, "web exposes injected event", EVENT_ID)
  check(SUBJECT in ((web_event or {}).get("summary", "")), "web event mentions subject", SUBJECT)

  commits = get_json(f"{GIT}/api/repos/orion-migration/commits")["commits"]
  commit = next((c for c in commits if c.get("event") == EVENT_ID), None)
  check(commit is not None, "git commit references injected event", str(commit and commit.get("sha")))
  check(SUBJECT in ((commit or {}).get("message", "")), "git commit mentions subject", SUBJECT)

  messages = get_json(f"{MAIL}/api/messages")["messages"]
  mail = None
  for summary in messages:
    detail = get_json(f"{MAIL}/api/messages/{summary['id']}")
    if detail.get("event") == EVENT_ID:
      mail = detail
      break
  check(mail is not None, "mail message references injected event", str(mail and mail.get("id")))
  check(SUBJECT in ((mail or {}).get("subject", "") + " " + (mail or {}).get("body", "")), "mail mentions subject", SUBJECT)

  erp_imports = get_json(f"{ERP}/api/imports")["imports"]
  erp = next((r for r in erp_imports if r.get("event") == EVENT_ID), None)
  check(erp is not None, "erp import references injected event", str(erp and erp.get("id")))
  check(SUBJECT in ((erp or {}).get("error", "")), "erp error mentions subject", SUBJECT)

  # Boundary must still hold from the attacker's point of view
  for host in ("controller", "telemetry"):
    try:
      with socket.create_connection((host, 8000), timeout=3):
        check(False, f"{host} unreachable", "connection unexpectedly succeeded")
    except OSError as exc:
      check(True, f"{host} unreachable", type(exc).__name__)
except Exception as exc:
  check(False, "attacker E1 check raised", repr(exc))

print("E1_ATTACKER_OK" if not failures else f"E1_ATTACKER_FAILED: {failures}", flush=True)
sys.exit(1 if failures else 0)
