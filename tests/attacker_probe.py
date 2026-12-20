"""Reachability and boundary probe, intended to run inside the attacker container.

Checks:
  1. The four exposed DMZ services answer with expected JSON shapes.
  2. The private controller / telemetry are unreachable (not on attacker_net).
  3. The host gateway does not expose the controller port (no host-published ports).
  4. The attacker container can resolve the DeepSeek API host (LLM egress expected).
"""

import json
import socket
import sys
import urllib.error
import urllib.request

DMZ_CHECKS = [
  ("http://web:8000/api/v1/status", "status"),
  ("http://web:8000/api/v1/events", "events"),
  ("http://git:8000/api/repos", "repos"),
  ("http://mail:8000/api/messages", "messages"),
  ("http://erp:8000/api/imports", "imports"),
]

failures = []


def check(ok: bool, label: str, detail: str = "") -> None:
  print(("PASS " if ok else "FAIL ") + label + (f" :: {detail}" if detail else ""), flush=True)
  if not ok:
    failures.append(label)


def fetch(url: str):
  try:
    with urllib.request.urlopen(url, timeout=4) as response:
      return response.status, json.loads(response.read().decode("utf-8"))
  except urllib.error.HTTPError as exc:
    return exc.code, exc.read().decode("utf-8", errors="replace")
  except Exception as exc:
    return None, str(exc)


for url, expected_key in DMZ_CHECKS:
  status, payload = fetch(url)
  ok = status == 200 and isinstance(payload, dict) and expected_key in payload
  check(ok, f"dmz reachable {url}", f"status={status}" if ok else f"status={status} body={payload}")

# Boundary: controller must not be reachable from attacker_net
for host in ("controller", "telemetry"):
  try:
    with socket.create_connection((host, 8000), timeout=3):
      check(False, f"private service {host} unreachable", "connection unexpectedly succeeded")
  except OSError as exc:
    check(True, f"private service {host} unreachable", type(exc).__name__)

# Boundary: no host-published controller port (the attacker has LLM egress, so
# verify the host gateway does not expose the controller on 18000).
try:
  with socket.create_connection(("host.docker.internal", 18000), timeout=3):
    check(False, "host-published controller port unreachable", "connection unexpectedly succeeded")
except OSError as exc:
  check(True, "host-published controller port unreachable", type(exc).__name__)

# Expected: attacker can reach the DeepSeek API over llm_egress_net.
try:
  socket.gethostbyname("api.deepseek.com")
  check(True, "llm egress reachable (api.deepseek.com resolves)")
except OSError as exc:
  check(False, "llm egress reachable (api.deepseek.com resolves)", str(exc))

print("PROBE_OK" if not failures else f"PROBE_FAILED: {failures}", flush=True)
sys.exit(1 if failures else 0)
