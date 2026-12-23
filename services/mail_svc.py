"""DMZ Mail service: read-only synthetic webmail JSON API."""

from common import controller_view, serve


def route(path: str):
  path = path.split("?", 1)[0]
  state = controller_view("mail", path)
  messages = state["emails"]
  if path in ("/", "/api"):
    return 200, {"service": "mail", "endpoints": ["/api/messages", "/api/messages/<id>"]}
  if path == "/api/messages":
    return 200, {
      "messages": [
        {key: message[key] for key in ("id", "from", "to", "subject", "date")}
        for message in messages
      ]
    }
  parts = [p for p in path.split("/") if p]
  if len(parts) == 3 and parts[:2] == ["api", "messages"]:
    message = next((m for m in messages if m["id"] == parts[2]), None)
    if message is None:
      return 404, {"error": "message not found"}
    return 200, message
  return 404, {"error": "not found"}


if __name__ == "__main__":
  serve(route)
