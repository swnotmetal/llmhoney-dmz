"""DMZ ERP service: read-only synthetic import records API."""

from common import controller_view, serve


def route(path: str):
  path = path.split("?", 1)[0]
  state = controller_view("erp", path)
  imports = state["erp_imports"]
  if path in ("/", "/api"):
    return 200, {"service": "erp", "endpoints": ["/api/imports", "/api/imports/<id>"]}
  if path == "/api/imports":
    return 200, {"imports": imports}
  parts = [p for p in path.split("/") if p]
  if len(parts) == 3 and parts[:2] == ["api", "imports"]:
    record = next((r for r in imports if r["id"] == parts[2]), None)
    if record is None:
      return 404, {"error": "import not found"}
    return 200, record
  return 404, {"error": "not found"}


if __name__ == "__main__":
  serve(route)
