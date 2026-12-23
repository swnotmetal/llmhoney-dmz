"""DMZ Git service: read-only synthetic repository metadata over HTTP."""

from common import controller_view, serve


def route(path: str):
  path = path.split("?", 1)[0]
  state = controller_view("git", path)
  repos = state["git_repos"]
  if path in ("/", "/api"):
    return 200, {
      "service": "git",
      "endpoints": ["/api/repos", "/api/repos/<name>", "/api/repos/<name>/commits", "/api/repos/<name>/files"],
    }
  if path == "/api/repos":
    return 200, {
      "repos": [
        {"name": r["name"], "description": r["description"], "default_branch": r["default_branch"]}
        for r in repos
      ]
    }
  parts = [p for p in path.split("/") if p]
  if len(parts) >= 3 and parts[0] == "api" and parts[1] == "repos":
    repo = next((r for r in repos if r["name"] == parts[2]), None)
    if repo is None:
      return 404, {"error": "repo not found"}
    if len(parts) == 3:
      return 200, repo
    if parts[3] == "commits":
      return 200, {"repo": repo["name"], "commits": repo["commits"]}
    if parts[3] == "files":
      return 200, {"repo": repo["name"], "files": repo["files"]}
  return 404, {"error": "not found"}


if __name__ == "__main__":
  serve(route)
