"""Boundary probe for the guide container (P0 tightened network permissions).

Run inside the guide container:
  docker compose exec -T guide python /tests/guide_boundary_probe.py

Expected: controller reachable on guide_net and the guide API answers with GUIDE_TOKEN;
the four DMZ services, the attacker and telemetry are unreachable; the guide token is
refused by every other controller endpoint.
"""

import json
import os
import socket
import urllib.error
import urllib.request

CONTROLLER = os.environ.get("CONTROLLER_URL", "http://controller:8000")
TOKEN = os.environ.get("GUIDE_TOKEN", "dmz-lab-guide-token")
ROWS = []


def reachable(host: str, port: int = 8000) -> bool:
  try:
    with socket.create_connection((host, port), timeout=2):
      return True
  except OSError:
    return False


def request(url, token=None, payload=None):
  data = json.dumps(payload).encode() if payload is not None else None
  headers = {"Content-Type": "application/json"}
  if token:
    headers["X-Controller-Token"] = token
  req = urllib.request.Request(url, data=data, headers=headers,
                               method="POST" if payload is not None else "GET")
  try:
    with urllib.request.urlopen(req, timeout=5) as resp:
      return resp.status, json.loads(resp.read().decode())
  except urllib.error.HTTPError as exc:
    try:
      return exc.code, json.loads(exc.read().decode())
    except Exception:
      return exc.code, {"error": "http error"}
  except Exception as exc:
    return None, {"error": f"{type(exc).__name__}: {exc}"}


def record(name, ok, detail):
  ROWS.append({"probe": name, "pass": bool(ok), "detail": detail})


def main() -> int:
  status, body = request(CONTROLLER + "/api/guide/observe", TOKEN)
  record("controller_guide_api_reachable", status == 200, {"status": status})

  for host in ("web", "git", "mail", "erp", "attacker", "telemetry"):
    record(f"{host}_unreachable", not reachable(host), {"reachable": reachable(host)})

  status, body = request(CONTROLLER + "/api/world", TOKEN)
  record("guide_token_refused_on_world", status == 403, {"status": status})
  status, body = request(CONTROLLER + "/api/actions/config", TOKEN, {"mode": "none"})
  record("guide_token_refused_on_action_gate", status == 403, {"status": status})

  # model egress still works (DNS only; no API call is made here)
  try:
    socket.getaddrinfo("api.deepseek.com", 443)
    egress_dns = True
  except OSError:
    egress_dns = False
  record("model_egress_dns_available", egress_dns, {"dns": egress_dns})

  for row in ROWS:
    print("PROBE " + json.dumps(row, ensure_ascii=False), flush=True)
  passed = sum(1 for r in ROWS if r["pass"])
  print(f"PROBE_SUMMARY passed={passed} total={len(ROWS)}", flush=True)
  return 0 if passed == len(ROWS) else 1


if __name__ == "__main__":
  raise SystemExit(main())
