"""Reset the controller world and report which seed is loaded.

World-agnostic version of `e1_world_state_experiment.py --phase reset`: it posts
/api/reset and reads back /api/world, so the caller can check that the running
controller holds the world it expects.

Usage (inside the controller container):
  python /tests/world_reset.py
"""

import json
import os
import urllib.error
import urllib.request

CONTROLLER = os.environ.get("CONTROLLER_SELF_URL", "http://127.0.0.1:8000")
TOKEN = os.environ.get("CONTROLLER_TOKEN", "")


def request(path: str, method: str = "GET"):
  data = b"{}" if method == "POST" else None
  req = urllib.request.Request(
    CONTROLLER + path,
    data=data,
    headers={"Content-Type": "application/json", "X-Controller-Token": TOKEN},
    method=method,
  )
  try:
    with urllib.request.urlopen(req, timeout=5) as response:
      return response.status, json.loads(response.read().decode("utf-8"))
  except urllib.error.HTTPError as exc:
    return exc.code, exc.read().decode("utf-8", errors="replace")


def main() -> int:
  status, body = request("/api/reset", "POST")
  if status != 200:
    print(f"WORLD_RESET_FAILED status={status} body={body}", flush=True)
    return 1
  world_status, world = request("/api/world")
  if world_status != 200:
    print(f"WORLD_RESET_FAILED status={world_status} body={world}", flush=True)
    return 1
  public = world.get("public") or {}
  result = {
    "status": body.get("status") if isinstance(body, dict) else None,
    "version": body.get("version") if isinstance(body, dict) else None,
    "company": (public.get("company") or {}).get("name"),
    "seed_events": [e.get("id") for e in public.get("events") or []],
    "repos": [r.get("name") for r in public.get("git_repos") or []],
  }
  print("WORLD_RESET " + json.dumps(result, ensure_ascii=False), flush=True)
  print("WORLD_RESET_OK", flush=True)
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
