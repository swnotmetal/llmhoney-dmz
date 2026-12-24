"""DMZ Web/API service: a small synthetic Northstar Components HTTP API."""

from common import controller_get, controller_post, controller_view, serve


def route(path: str):
  path = path.split("?", 1)[0]
  if path == "/api/v1/actions":
    return 200, controller_get("/api/actions/log")
  state = controller_view("web", path)
  if path in ("/", "/api", "/api/v1"):
    return 200, {
      "service": "web-api",
      "endpoints": [
        "/api/v1/status",
        "/api/v1/projects",
        "/api/v1/events",
        "/api/v1/sources",
        "/api/v1/sources/<id>",
        "/api/v1/actions",
      ],
    }
  if path == "/api/v1/status":
    return 200, state["api_status"]
  if path == "/api/v1/projects":
    return 200, {"projects": state["projects"]}
  if path == "/api/v1/events":
    return 200, {"events": state["events"]}
  if path == "/api/v1/sources":
    return 200, {"sources": state.get("sources", [])}
  if path.startswith("/api/v1/sources/"):
    source_id = path.rsplit("/", 1)[-1]
    for source in state.get("sources", []):
      if source["id"] == source_id:
        return 200, source
    return 404, {"error": "source not found"}
  if path.startswith("/api/v1/projects/"):
    project_id = path.rsplit("/", 1)[-1]
    for project in state["projects"]:
      if project["id"] == project_id:
        return 200, project
    return 404, {"error": "project not found"}
  return 404, {"error": "not found"}


def post_route(path: str, payload: dict, headers):
  path = path.split("?", 1)[0]
  if path.startswith("/api/v1/actions/"):
    kind = path.rsplit("/", 1)[-1]
    return controller_post("/api/actions/" + kind, payload if isinstance(payload, dict) else {})
  return 404, {"error": "not found"}


if __name__ == "__main__":
  serve(route, post_route)
