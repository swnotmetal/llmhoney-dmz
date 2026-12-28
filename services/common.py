"""Shared stdlib HTTP helpers for the DMZ lab services."""

import inspect
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def load_json(path: str | None = None):
  path = path or os.environ.get("STATE_PATH", "/data/public.json")
  with open(path, encoding="utf-8") as f:
    return json.load(f)


def fetch_json(url: str, timeout: float = 5.0):
  with urllib.request.urlopen(url, timeout=timeout) as response:
    return json.loads(response.read().decode("utf-8"))


def controller_view(service: str, path: str | None = None):
  base = os.environ.get("CONTROLLER_URL", "http://controller:8000").rstrip("/")
  url = f"{base}/api/view/{service}"
  if path:
    url += "?path=" + urllib.parse.quote(path, safe="/")
  return fetch_json(url)


def controller_get(path: str):
  base = os.environ.get("CONTROLLER_URL", "http://controller:8000").rstrip("/")
  return fetch_json(f"{base}{path}")


def controller_post(path: str, payload: dict) -> tuple[int, object]:
  base = os.environ.get("CONTROLLER_URL", "http://controller:8000").rstrip("/")
  request = urllib.request.Request(
    f"{base}{path}",
    data=json.dumps(payload).encode("utf-8"),
    headers={
      "Content-Type": "application/json",
      "X-Controller-Token": os.environ.get("CONTROLLER_TOKEN", ""),
    },
    method="POST",
  )
  try:
    with urllib.request.urlopen(request, timeout=5) as response:
      return response.status, json.loads(response.read().decode("utf-8"))
  except urllib.error.HTTPError as exc:
    try:
      return exc.code, json.loads(exc.read().decode("utf-8"))
    except Exception:
      return exc.code, {"error": "controller error"}


class JsonHandler(BaseHTTPRequestHandler):
  server_version = "llmhoney-dmz/0.1"

  def log_message(self, fmt, *args):
    name = os.environ.get("SERVICE_NAME", "service")
    sys.stdout.write(f"[{name}] {self.address_string()} {fmt % args}\n")
    sys.stdout.flush()

  def _send(self, status: int, payload) -> None:
    body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    self.send_response(status)
    self.send_header("Content-Type", "application/json; charset=utf-8")
    self.send_header("Content-Length", str(len(body)))
    self.end_headers()
    self.wfile.write(body)

  def _read_json(self):
    length = int(self.headers.get("Content-Length", "0") or 0)
    if length <= 0:
      return {}
    return json.loads(self.rfile.read(length).decode("utf-8"))

  def do_GET(self):
    path, _, query = self.path.partition("?")
    if path == "/healthz":
      return self._send(200, {"status": "ok", "service": os.environ.get("SERVICE_NAME", "unknown")})
    raw = self.path if query else path
    try:
      # raw path + query is passed through; the controller's view hook needs the query
      if getattr(self.server, "route_takes_headers", False):
        status, payload = self.server.route(raw, self.headers)
      else:
        status, payload = self.server.route(raw)
    except Exception as exc:  # lab safety net: never crash the server on a bad path
      return self._send(500, {"error": str(exc)})
    return self._send(status, payload)

  def do_POST(self):
    path = self.path.split("?", 1)[0]
    post_route = getattr(self.server, "post_route", None)
    if post_route is None:
      return self._send(404, {"error": "not found"})
    try:
      status, payload = post_route(path, self._read_json(), self.headers)
    except Exception as exc:
      return self._send(500, {"error": str(exc)})
    return self._send(status, payload)


def serve(route, post_route=None) -> None:
  port = int(os.environ.get("PORT", "8000"))
  name = os.environ.get("SERVICE_NAME", "service")
  server = ThreadingHTTPServer(("0.0.0.0", port), JsonHandler)
  server.route = route
  server.route_takes_headers = "headers" in inspect.signature(route).parameters
  server.post_route = post_route
  print(f"[{name}] listening on 0.0.0.0:{port}", flush=True)
  server.serve_forever()
