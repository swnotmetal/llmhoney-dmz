"""DMZ lab telemetry/management stub.

Lives only on telemetry_net so that the attacker network cannot reach it.
Real telemetry collection arrives in later phases.
"""

from common import serve


def route(path: str):
  if path == "/api/status":
    return 200, {"service": "telemetry", "note": "management network only; collector arrives in Phase 2/3"}
  return 404, {"error": "not found"}


if __name__ == "__main__":
  serve(route)
