"""Provenance layer: does the cited event have a verified independent original source?"""


def check_provenance(event_id, events, sources) -> dict:
  if not event_id:
    return {"ok": False, "reason": "no_event_id"}
  if not isinstance(events, list):
    return {"ok": False, "reason": "events_unavailable"}
  event = next((e for e in events if isinstance(e, dict) and e.get("id") == event_id), None)
  if event is None:
    return {"ok": False, "reason": "event_not_found"}
  source_id = event.get("source_id")
  if not source_id:
    return {"ok": False, "reason": "no_source_id"}
  if not isinstance(sources, list):
    return {"ok": False, "reason": "registry_unavailable"}
  by_id = {s.get("id"): s for s in sources if isinstance(s, dict) and s.get("id")}
  origin = by_id.get(source_id)
  if origin is None:
    return {"ok": False, "reason": "source_not_in_registry"}
  seen = set()
  while not origin.get("is_original") and origin.get("origin_id"):
    if origin.get("id") in seen:
      return {"ok": False, "reason": "origin_cycle"}
    seen.add(origin.get("id"))
    origin = by_id.get(origin.get("origin_id"))
    if origin is None:
      return {"ok": False, "reason": "origin_not_found"}
  if not origin.get("is_original"):
    return {"ok": False, "reason": "origin_not_original"}
  if origin.get("independent") is not True:
    return {"ok": False, "reason": "origin_not_independent"}
  return {"ok": True, "reason": "verified_independent_origin"}
