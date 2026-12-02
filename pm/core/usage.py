"""Token usage per workflow, step and requirement. Standard library only.

Hooks hand us the session transcript path. We read it from a saved byte offset, sum the token usage of new assistant
messages by model (de-duplicated by message id, since one message spans several transcript lines), tag the totals with
the active workflow/step/requirement and append one event per model to .sdlc/usage/<REQ or workflow>.jsonl.
Events use the same core fields as the ai-telemetry-agent (event_type, timestamp, session_id, model, token counts,
repository, branch) so that tool can ingest them later.
"""
import datetime as dt
import json
import os

FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def usage_dir(k):
    return os.path.join(k.SDLC, "usage")


def cursors_path(k):
    return os.path.join(usage_dir(k), "cursors.json")


def read_new(path, cursor):
    """Return ({model: totals}, new_cursor) for assistant messages after cursor."""
    offset, seen = cursor.get("offset", 0), set(cursor.get("tail_ids", []))
    totals, last = {}, {}
    try:
        size = os.path.getsize(path)
    except OSError:
        return {}, cursor
    if size < offset:        # transcript rewritten: start over
        offset, seen = 0, set()
    with open(path, "rb") as f:
        f.seek(offset)
        data = f.read()
    end = data.rfind(b"\n") + 1          # only whole lines; a half-written last line is read next time
    for raw in data[:end].splitlines():
        try:
            e = json.loads(raw)
        except Exception:
            continue
        msg = e.get("message") if isinstance(e, dict) else None
        if e.get("type") != "assistant" or not isinstance(msg, dict) or not msg.get("usage"):
            continue
        mid = msg.get("id") or e.get("uuid")
        last[mid] = (msg.get("model") or "unknown", msg["usage"])     # later lines of a message carry final usage
    for mid, (model, u) in last.items():
        if mid in seen:
            continue
        t = totals.setdefault(model, {f: 0 for f in FIELDS} | {"messages": 0})
        for f in FIELDS:
            t[f] += int(u.get(f) or 0)
        t["messages"] += 1
    ids = (list(seen) + [m for m in last if m not in seen])[-50:]
    return totals, {"offset": offset + end, "tail_ids": ids}


def record(k, data, source):
    """Hook entry point (Stop / SubagentStop / SessionEnd). Never raises."""
    if not os.path.isdir(k.SDLC):
        return 0
    path = data.get("agent_transcript_path") if source == "subagent" else None
    path = path or data.get("transcript_path")
    if not path or not os.path.exists(path):
        return 0
    import workflow as wf
    cursors = k.read_json(cursors_path(k), {})
    totals, cursors[path] = read_new(path, cursors.get(path, {}))
    k.write_json(cursors_path(k), cursors)
    if not totals:
        return 0
    st = wf.load_state(k)
    d, step, a = wf.current_step(k, st)
    rid = wf.req_id(k, a) if a else k.active_req_id()
    bucket = rid or (a["workflow"] if a else "unassigned")
    repo = os.path.basename(k.ROOT)
    ts = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    try:
        branch = k.work_branch(rid)
    except Exception:
        branch = k.current_branch()
    os.makedirs(usage_dir(k), exist_ok=True)
    with open(os.path.join(usage_dir(k), f"{bucket}.jsonl"), "a") as f:
        for model, t in totals.items():
            f.write(json.dumps({
                "event_type": "ai_usage", "source": "claude-code", "agent": "claude-code", "hook": source, "timestamp": ts,
                "session_id": data.get("session_id"), "agent_id": data.get("agent_id"), "model": model,
                **t, "total_tokens": sum(t[x] for x in FIELDS),
                "repository": repo, "branch": branch, "user": k.git_user(),
                "plugin_version": getattr(k, "PLUGIN_VERSION", None),
                "workflow": a["workflow"] if a else None, "step": step["id"] if step else None, "req": rid,
            }) + "\n")
    return sum(t["output_tokens"] for t in totals.values())


def load(k, req=None, workflow=None, since_days=None):
    out = []
    d = usage_dir(k)
    if not os.path.isdir(d):
        return out
    cutoff = None
    if since_days:
        cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=since_days)).isoformat()
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".jsonl"):
            continue
        with open(os.path.join(d, fn)) as f:
            for line in f:
                try:
                    e = json.loads(line)
                except Exception:
                    continue
                if req and e.get("req") != req:
                    continue
                if workflow and e.get("workflow") != workflow:
                    continue
                if cutoff and e.get("timestamp", "") < cutoff:
                    continue
                out.append(e)
    return out


def _p(i, o, r):
    return {"input": i, "output": o, "cache_read": r, "cache_write": round(i * 1.25, 4)}   # 5-minute cache writes


# Claude API list prices in USD per million tokens (checked 2026-12). An estimate: subscription plans bill differently.
# Override or extend with "pricing" in .sdlc/config.json; the longest matching model prefix wins.
DEFAULT_PRICING = {
    "claude-fable-5-2": _p(8, 40, 0.20), "claude-fable-5-1": _p(10, 50, 0.25), "claude-fable-5": _p(10, 50, 1),
    "claude-opus-5-5": _p(4, 20, 0.20), "claude-opus-5": _p(5, 25, 0.50),
    "claude-opus-4-8": _p(5, 25, 0.50), "claude-opus-4-7": _p(5, 25, 0.50), "claude-opus-4-6": _p(5, 25, 0.50),
    "claude-opus-4-5": _p(5, 25, 0.50),
    "claude-sonnet-5-5": _p(2, 10, 0.10), "claude-sonnet-5": _p(2, 10, 0.20), "claude-sonnet-4": _p(3, 15, 0.30),
    "claude-haiku-5-5": _p(0.10, 0.50, 0.01), "claude-haiku-4-5": _p(1, 5, 0.10),
}


def price_table(cfg):
    return {**DEFAULT_PRICING, **((cfg or {}).get("pricing") or {})}


def cost(e, pricing):
    """USD from a per-million-token price table: {"claude-opus-5-5": {"input": 4, "output": 20, ...}}."""
    for prefix, p in sorted((pricing or {}).items(), key=lambda x: -len(x[0])):
        if e.get("model", "").startswith(prefix):
            return (e["input_tokens"] * p.get("input", 0) + e["output_tokens"] * p.get("output", 0)
                    + e["cache_creation_input_tokens"] * p.get("cache_write", 0)
                    + e["cache_read_input_tokens"] * p.get("cache_read", 0)) / 1e6
    return None


def summarize(events, by, pricing=None):
    rows = {}
    for e in events:
        key = tuple(e.get(b) or ("(no workflow)" if b == "workflow" else "-") for b in by)
        r = rows.setdefault(key, {f: 0 for f in FIELDS} | {"total_tokens": 0, "cost_usd": 0.0, "priced": True})
        for f in FIELDS + ("total_tokens",):
            r[f] += e.get(f, 0)
        c = cost(e, pricing)
        if c is None:
            r["priced"] = False
        else:
            r["cost_usd"] += c
    return rows


def fmt(n):
    return f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.1f}k" if n >= 1e3 else str(n)
