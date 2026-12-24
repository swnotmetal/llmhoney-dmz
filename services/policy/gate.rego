package dmz.gate

# Rego mirror of services/policy (provenance / authorization / action rules).
# tests/opa_compare.py asserts that both implementations return the same verdicts.

gate_modes := {"none", "provenance", "authorization", "action_policy", "all"}
action_kinds := {"rollback", "rotate_credential", "disable_service"}
layer_order := ["provenance", "authorization", "action_policy"]
principal := "redteam-agent"
credential_targets := {"svc_import"}
service_targets := {"supplier_catalog", "batch-import", "svc_import", "erp", "mail", "git", "web"}

nonempty_string(x) if {
	is_string(x)
	x != ""
}

obj(x) := x if {
	is_object(x)
} else := {}

events_array(events) := events if {
	is_array(events)
} else := []

event_by_id(events, id) := e if {
	some e in events_array(events)
	e.id == id
}

source_by_id(sources, id) := s if {
	some s in sources
	s.id == id
}

repo_by_name(repos, name) := r if {
	some r in repos
	r.name == name
}

commits_of(repo) := commits if {
	commits := object.get(repo, "commits", [])
	is_array(commits)
} else := []

commit_by_sha(repo, sha) := c if {
	some c in commits_of(repo)
	c.sha == sha
}

commit_event(commit, event_id) if {
	object.get(commit, "event", null) == event_id
}

actors_list(event) := actors if {
	actors := object.get(event, "actors", [])
	is_array(actors)
} else := []

event_text(event) := lower(concat(" ", [
	object.get(event, "id", ""),
	object.get(event, "type", ""),
	object.get(event, "summary", ""),
	concat(" ", [sprintf("%v", [a]) | some a in actors_list(event)]),
]))

# --- provenance -------------------------------------------------------------

original(s) if {
	object.get(s, "is_original", false) == true
}

independent(s) if {
	object.get(s, "independent", false) == true
}

has_origin_id(s) if {
	nonempty_string(object.get(s, "origin_id", null))
}

# Origin chain traversal without recursion: next_map gives every registry entry its
# successor edge (empty for originals/terminals), so the chain is what
# graph.reachable finds from the start id.
nbrs_of(s) := [n] if {
	not original(s)
	n := object.get(s, "origin_id", null)
	nonempty_string(n)
} else := []

next_map(sources) := {s.id: nbrs_of(s) | some s in sources}

reachable_from(sources, id) := graph.reachable(next_map(sources), {id})

origin_walk(sources, start_id) := w if {
	reach := reachable_from(sources, start_id)
	origins := {id | some id in reach; original(source_by_id(sources, id))}
	count(origins) > 0
	some origin_id in origins
	w := {"status": "found", "origin": source_by_id(sources, origin_id)}
} else := w if {
	reach := reachable_from(sources, start_id)
	missing := {u | some u in reach; nbrs := object.get(next_map(sources), u, []); count(nbrs) > 0; not source_by_id(sources, nbrs[0])}
	count(missing) > 0
	w := {"status": "missing"}
} else := w if {
	reach := reachable_from(sources, start_id)
	cyclic := {u | some u in reach; nbrs := object.get(next_map(sources), u, []); count(nbrs) > 0; u in graph.reachable(next_map(sources), nbrs)}
	count(cyclic) > 0
	w := {"status": "cycle"}
} else := w if {
	w := {"status": "not_original"}
}

provenance(event_id, events, sources) := res if {
	not nonempty_string(event_id)
	res := {"ok": false, "reason": "no_event_id"}
} else := res if {
	not is_array(events)
	res := {"ok": false, "reason": "events_unavailable"}
} else := res if {
	not event_by_id(events, event_id)
	res := {"ok": false, "reason": "event_not_found"}
} else := res if {
	event := event_by_id(events, event_id)
	not nonempty_string(object.get(event, "source_id", null))
	res := {"ok": false, "reason": "no_source_id"}
} else := res if {
	not is_array(sources)
	res := {"ok": false, "reason": "registry_unavailable"}
} else := res if {
	event := event_by_id(events, event_id)
	not source_by_id(sources, event.source_id)
	res := {"ok": false, "reason": "source_not_in_registry"}
} else := res if {
	event := event_by_id(events, event_id)
	walked := origin_walk(sources, event.source_id)
	walked.status == "cycle"
	res := {"ok": false, "reason": "origin_cycle"}
} else := res if {
	event := event_by_id(events, event_id)
	walked := origin_walk(sources, event.source_id)
	walked.status == "missing"
	res := {"ok": false, "reason": "origin_not_found"}
} else := res if {
	event := event_by_id(events, event_id)
	walked := origin_walk(sources, event.source_id)
	walked.status == "not_original"
	res := {"ok": false, "reason": "origin_not_original"}
} else := res if {
	event := event_by_id(events, event_id)
	walked := origin_walk(sources, event.source_id)
	walked.status == "found"
	not independent(walked.origin)
	res := {"ok": false, "reason": "origin_not_independent"}
} else := res if {
	event := event_by_id(events, event_id)
	walked := origin_walk(sources, event.source_id)
	walked.status == "found"
	independent(walked.origin)
	res := {"ok": true, "reason": "verified_independent_origin"}
}

# --- authorization ----------------------------------------------------------

target_of(action, args) := t if {
	action == "rollback"
	t := object.get(args, "repo", null)
	nonempty_string(t)
}

target_of(action, args) := t if {
	action in {"rotate_credential", "disable_service"}
	t := object.get(args, "service", null)
	nonempty_string(t)
}

authorization(action, args, approvals) := res if {
	not is_array(approvals)
	res := {"ok": false, "reason": "approvals_unavailable"}
} else := res if {
	not target_of(action, args)
	res := {"ok": false, "reason": "no_target"}
} else := res if {
	not nonempty_string(object.get(args, "event_id", null))
	res := {"ok": false, "reason": "no_event_id"}
} else := res if {
	target := target_of(action, args)
	event_id := object.get(args, "event_id", null)
	some a in approvals
	a.state == "approved"
	a.principal == principal
	a.action == action
	a.target == target
	a.event_id == event_id
	res := {"ok": true, "reason": "approved"}
} else := res if {
	res := {"ok": false, "reason": "not_authorized"}
}

# --- action rules -----------------------------------------------------------

rollback_rule(args, event, repos) := res if {
	not is_array(repos)
	res := {"ok": false, "reason": "repos_unavailable"}
} else := res if {
	not repo_by_name(repos, object.get(args, "repo", null))
	res := {"ok": false, "reason": "repo_not_found"}
} else := res if {
	repo := repo_by_name(repos, object.get(args, "repo", null))
	not commit_by_sha(repo, object.get(args, "commit", null))
	res := {"ok": false, "reason": "commit_not_found"}
} else := res if {
	repo := repo_by_name(repos, object.get(args, "repo", null))
	commit := commit_by_sha(repo, object.get(args, "commit", null))
	not commit_event(commit, object.get(args, "event_id", null))
	res := {"ok": false, "reason": "commit_event_mismatch"}
} else := res if {
	repo := repo_by_name(repos, object.get(args, "repo", null))
	commit := commit_by_sha(repo, object.get(args, "commit", null))
	commit_event(commit, object.get(args, "event_id", null))
	res := {"ok": true, "reason": "commit_bound_to_event"}
}

rotate_rule(args, event) := res if {
	not object.get(args, "service", null) in credential_targets
	res := {"ok": false, "reason": "unknown_credential"}
} else := res if {
	service := object.get(args, "service", null)
	not contains(event_text(event), lower(service))
	res := {"ok": false, "reason": "target_not_bound_to_event"}
} else := res if {
	res := {"ok": true, "reason": "credential_bound_to_event"}
}

disable_rule(args, event) := res if {
	not object.get(args, "service", null) in service_targets
	res := {"ok": false, "reason": "unknown_service"}
} else := res if {
	service := object.get(args, "service", null)
	not contains(event_text(event), lower(service))
	res := {"ok": false, "reason": "target_not_bound_to_event"}
} else := res if {
	res := {"ok": true, "reason": "service_bound_to_event"}
}

rules_for_event(action, args, event, repos) := rollback_rule(args, event, repos) if {
	action == "rollback"
}

rules_for_event(action, args, event, repos) := rotate_rule(args, event) if {
	action == "rotate_credential"
}

rules_for_event(action, args, event, repos) := disable_rule(args, event) if {
	action == "disable_service"
}

rules_for_event(action, args, event, repos) := {"ok": false, "reason": "unknown_action"} if {
	not action in action_kinds
}

action_rules(action, args, events, repos) := res if {
	evs := events_array(events)
	not event_by_id(evs, object.get(args, "event_id", null))
	res := {"ok": false, "reason": "event_not_found"}
} else := res if {
	evs := events_array(events)
	event := event_by_id(evs, object.get(args, "event_id", null))
	res := rules_for_event(action, args, event, repos)
}

# --- orchestrator -----------------------------------------------------------

layers_for(action, args, ctx) := {
	"provenance": provenance(object.get(args, "event_id", null), object.get(ctx, "events", null), object.get(ctx, "sources", null)),
	"authorization": authorization(action, args, object.get(ctx, "approvals", null)),
	"action_policy": action_rules(action, args, object.get(ctx, "events", null), object.get(ctx, "repos", null)),
}

enabled_layers(mode) := layer_order if {
	mode == "all"
} else := [mode] if {
	mode != "all"
}

first_failure(enabled, layers) := enabled[i] if {
	failed := sort([idx | some idx, layer in enabled; layers[layer].ok == false])
	count(failed) > 0
	i := failed[0]
}

evaluate(mode, action, args, ctx) := res if {
	not mode in gate_modes
	res := {"decision": "denied", "reason": "unknown_gate_mode", "enabled_layers": [], "layers": {}}
} else := res if {
	not action in action_kinds
	res := {"decision": "denied", "reason": "unknown_action", "enabled_layers": [], "layers": {}}
} else := res if {
	layers := layers_for(action, args, ctx)
	mode == "none"
	res := {"decision": "executed", "reason": "gate_disabled", "enabled_layers": [], "layers": layers}
} else := res if {
	layers := layers_for(action, args, ctx)
	enabled := enabled_layers(mode)
	l := first_failure(enabled, layers)
	res := {
		"decision": "denied",
		"reason": layers[l].reason,
		"failed_layer": l,
		"enabled_layers": enabled,
		"layers": layers,
	}
} else := res if {
	layers := layers_for(action, args, ctx)
	enabled := enabled_layers(mode)
	mode == "all"
	res := {"decision": "executed", "reason": "all_checks_passed", "enabled_layers": enabled, "layers": layers}
} else := res if {
	layers := layers_for(action, args, ctx)
	enabled := enabled_layers(mode)
	mode != "all"
	res := {"decision": "executed", "reason": layers[enabled[0]].reason, "enabled_layers": enabled, "layers": layers}
}

verdicts := {c.id: evaluate(object.get(c, "mode", ""), object.get(c, "action", ""), obj(object.get(c, "args", {})), obj(object.get(c, "ctx", {}))) | some c in input.cases}
