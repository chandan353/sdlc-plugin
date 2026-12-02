"""`sdlc dashboard`: one self-contained HTML page with the project's requirements, the running workflow, approvals,
recent activity and token use, built from .sdlc/ only. Standard library only; no external scripts or fonts.

    sdlc dashboard                  write .sdlc/dashboard.html (kept out of git) and print its path
    sdlc dashboard --serve [--port 8765] [--open]
                                    serve it on 127.0.0.1, rebuilt on every load and refreshed every 15 seconds
"""
import datetime as dt
import html
import http.server
import json
import os
import webbrowser

import usage
import workflow as wf

STATUS_ORDER = {"blocked": 0, "active": 1, "in-review": 2, "draft": 3, "done": 4}


def collect(k):
    st = wf.load_state(k)
    ps = wf.project_status(k)
    d, step, a = wf.current_step(k, st)
    cfg = k.config()
    reqs = []
    for r in k.load_reqs():
        try:
            tier, _ = k.risk_tier(k.scope_paths(r), cfg) if r.scope else ("-", None)
        except Exception:
            tier = "-"
        cov = k.scenario_coverage(r.id)
        reqs.append({"id": r.id, "title": r.title, "status": r.status, "owner": r.meta.get("owner", ""),
                     "branch": r.meta.get("branch", ""), "type": r.meta.get("type", ""), "risk": tier,
                     "acs_done": len(r.acs) - len(r.open_acs), "acs": len(r.acs),
                     "scenarios": len(cov), "scenarios_tested": sum(1 for s in cov if s["tests"]),
                     "pr": r.meta.get("pr", ""), "path": r.relpath})
    reqs.sort(key=lambda r: (STATUS_ORDER.get(r["status"], 9), r["id"]))
    active = None
    if a and d:
        active = {"title": a["title"], "req": wf.req_id(k, a), "started": a.get("started", ""), "branch": a.get("branch"),
                  "steps": [{"id": s["id"], "title": s["title"],
                             "state": "done" if i < a["step"] else "current" if i == a["step"] else "todo",
                             "gates": [g["id"] for g in s.get("gates", []) if g["type"] == "human-approve"]}
                            for i, s in enumerate(d["steps"])]}
    approvals = []
    for run in ([a] if a else []) + list(reversed(st.get("finished", []))):
        for sid, gates in (run.get("approvals") or {}).items():
            for gid, ap in (gates or {}).items():
                approvals.append({"workflow": run.get("title"), "req": run.get("req") or "", "step": sid, "gate": gid,
                                  "approved": bool(ap.get("approved")), "auto": bool(ap.get("auto")),
                                  "answer": ap.get("answer", ""), "at": ap.get("at", "")})
    approvals.sort(key=lambda x: x["at"], reverse=True)
    finished = [{"title": f.get("title"), "req": f.get("req") or "", "outcome": f.get("outcome"),
                 "started": f.get("started", ""), "ended": f.get("ended", ""), "reason": f.get("reason", "")}
                for f in reversed(st.get("finished", []))][:15]
    log = sorted(k.read_log(), key=lambda e: e.get("ts") or e.get("timestamp") or "", reverse=True)[:25]
    events = usage.load(k)
    pricing = usage.price_table(cfg)
    by_req = usage.summarize(events, ("req",), pricing)
    by_wf = usage.summarize(events, ("workflow",), pricing)
    days = {}
    for e in events:
        days[e.get("timestamp", "")[:10]] = days.get(e.get("timestamp", "")[:10], 0) + e.get("total_tokens", 0)
    last14 = [(dt.date.today() - dt.timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
    return {"project": os.path.basename(k.ROOT), "generated": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "branch": ps["branch"], "active": active, "reqs": reqs, "approvals": approvals[:30], "finished": finished,
            "log": log, "escalations": ps["escalations"], "in_review": ps["in_review"],
            "tokens_total": sum(e.get("total_tokens", 0) for e in events),
            "cost_total": sum(r["cost_usd"] for r in by_req.values()) if events and all(r["priced"] for r in by_req.values()) else None,
            "tokens_by_req": sorted(((key[0], r["total_tokens"]) for key, r in by_req.items()), key=lambda x: -x[1])[:10],
            "tokens_by_workflow": sorted(((key[0], r["total_tokens"]) for key, r in by_wf.items()), key=lambda x: -x[1])[:10],
            "tokens_by_day": [(day, days.get(day, 0)) for day in last14]}


CSS = """
:root{--bg:#f7f7f5;--panel:#fff;--text:#1f2328;--muted:#656d76;--line:#e4e4e0;--accent:#2f6feb;--ok:#1a7f37;
--warn:#9a6700;--bad:#cf222e;--chip:#eef1f5}
@media (prefers-color-scheme:dark){:root{--bg:#0f1115;--panel:#171a21;--text:#e6e8eb;--muted:#9aa4b2;--line:#2a2f3a;
--accent:#6ea8ff;--ok:#3fb950;--warn:#d29922;--bad:#f85149;--chip:#222833}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 system-ui,-apple-system,
Segoe UI,Roboto,sans-serif}main{max-width:1180px;margin:0 auto;padding:20px 16px 40px}
h1{font-size:20px;margin:0}h2{font-size:15px;margin:0 0 10px}.sub{color:var(--muted);font-size:12px}
header{display:flex;justify-content:space-between;align-items:baseline;gap:12px;flex-wrap:wrap;margin-bottom:16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:16px}
.tile,.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.tile b{display:block;font-size:22px}.tile span{color:var(--muted);font-size:12px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:820px){.grid{grid-template-columns:1fr}}
.panel{margin-bottom:16px;overflow-x:auto}table{width:100%;border-collapse:collapse}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top;white-space:nowrap}
td.wrap{white-space:normal;min-width:180px}th{color:var(--muted);font-weight:600;font-size:12px}
.chip{display:inline-block;padding:1px 8px;border-radius:999px;background:var(--chip);font-size:12px}
.s-blocked{color:var(--bad)}.s-active{color:var(--accent)}.s-in-review{color:var(--warn)}.s-done{color:var(--ok)}
.r-high{color:var(--bad)}.r-medium{color:var(--warn)}.r-low{color:var(--ok)}
.steps{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}.step{border:1px solid var(--line);border-radius:8px;
padding:6px 10px;font-size:12px}.step.done{color:var(--ok)}.step.current{border-color:var(--accent);color:var(--accent);
font-weight:600}.step.todo{color:var(--muted)}
.bar{display:flex;align-items:center;gap:8px;margin:4px 0}.bar i{display:block;height:10px;border-radius:5px;
background:var(--accent);min-width:2px}.bar span{flex:none;width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
font-size:12px}.bar em{font-style:normal;color:var(--muted);font-size:12px}
.cols{display:flex;align-items:flex-end;gap:4px;height:90px}.cols div{flex:1;background:var(--accent);border-radius:3px 3px 0 0;
min-height:1px}.cols+.days{display:flex;justify-content:space-between;color:var(--muted);font-size:11px}
input{width:100%;max-width:320px;padding:6px 10px;border:1px solid var(--line);border-radius:8px;background:var(--panel);
color:var(--text);margin-bottom:8px}.ok{color:var(--ok)}.bad{color:var(--bad)}.muted{color:var(--muted)}
.empty{color:var(--muted);font-size:13px}
"""


def fmt(n):
    return usage.fmt(n)


def render(d, refresh=None):
    e = lambda s: html.escape(str(s if s is not None else ""))    # noqa: E731
    a = d["active"]
    counts = {}
    for r in d["reqs"]:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    tiles = [("Requirements", len(d["reqs"])), ("Active", counts.get("active", 0)),
             ("In review", counts.get("in-review", 0)), ("Blocked", counts.get("blocked", 0)),
             ("Tokens", fmt(d["tokens_total"]) + (f" · ${d['cost_total']:.2f}" if d["cost_total"] is not None else ""))]
    out = [f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
           + (f"<meta http-equiv=refresh content={refresh}>" if refresh else "")
           + f"<title>SDLC: {e(d['project'])}</title><style>{CSS}</style></head><body><main>",
           f"<header><div><h1>{e(d['project'])}</h1><div class=sub>branch {e(d['branch'] or '-')}</div></div>"
           f"<div class=sub>updated {e(d['generated'][:16].replace('T', ' '))}"
           + (f" · refreshes every {refresh}s" if refresh else " · run <code>sdlc dashboard</code> to update") + "</div></header>",
           "<div class=tiles>" + "".join(f"<div class=tile><b>{e(v)}</b><span>{e(k)}</span></div>" for k, v in tiles) + "</div>"]
    out.append("<div class=panel><h2>Running workflow</h2>")
    if a:
        cur = next((s for s in a["steps"] if s["state"] == "current"), None)
        out.append(f"<div><b>{e(a['title'])}</b>{' for <b>' + e(a['req']) + '</b>' if a['req'] else ''}"
                   f" <span class=sub>started {e(a['started'][:16].replace('T', ' '))}</span></div><div class=steps>"
                   + "".join(f"<div class='step {s['state']}'>{'✓ ' if s['state'] == 'done' else ''}{i}. {e(s['title'])}"
                             + (" 🔒" if s["gates"] else "") + "</div>" for i, s in enumerate(a["steps"], 1)) + "</div>"
                   + (f"<div class=sub>Now: {e(cur['title'])}" + (" (needs your approval: " + e(', '.join(cur['gates'])) + ")" if cur["gates"] else "")
                      + "</div>" if cur else "")
                   + "<div class=sub>🔒 = a step that asks for your approval</div>")
    else:
        out.append("<div class=empty>No workflow is running. Type /sdlc in Claude Code to start one.</div>")
    out.append("</div>")
    if d["escalations"]:
        out.append("<div class=panel><h2 class=bad>Needs a human</h2><ul>" + "".join(
            f"<li><b>{e(x['id'])}</b> {e(x['title'])}</li>" for x in d["escalations"]) + "</ul></div>")
    rows = "".join(
        f"<tr data-q='{e((r['id'] + ' ' + r['title'] + ' ' + r['status'] + ' ' + r['owner']).lower())}'>"
        f"<td><b>{e(r['id'])}</b></td><td class=wrap>{e(r['title'])}</td><td><span class='chip s-{e(r['status'])}'>{e(r['status'])}</span></td>"
        f"<td>{r['acs_done']}/{r['acs']}</td><td>{r['scenarios_tested']}/{r['scenarios']}</td>"
        f"<td class='r-{e(r['risk'])}'>{e(r['risk'])}</td><td>{e(r['owner'])}</td><td>{e(r['branch'])}</td>"
        f"<td>{'<a href=' + e(r['pr']) + '>PR</a>' if r['pr'].startswith('http') else e(r['pr'])}</td></tr>"
        for r in d["reqs"])
    out.append("<div class=panel><h2>Requirements</h2>"
               + ("<input id=q placeholder='Filter by id, title, status or owner'><table id=reqs><tr><th>ID</th><th>Title</th>"
                  "<th>Status</th><th>Criteria</th><th>Scenarios tested</th><th>Risk</th><th>Owner</th><th>Branch</th>"
                  f"<th>PR</th></tr>{rows}</table>" if d["reqs"] else "<div class=empty>No requirements yet.</div>") + "</div>")
    out.append("<div class=grid><div class=panel><h2>Approvals</h2>")
    if d["approvals"]:
        out.append("<table><tr><th>When</th><th>Workflow</th><th>Step</th><th>Gate</th><th>Answer</th></tr>" + "".join(
            f"<tr><td>{e(x['at'][:16].replace('T', ' '))}</td><td>{e(x['workflow'])}{' · ' + e(x['req']) if x['req'] else ''}</td>"
            f"<td>{e(x['step'])}</td><td>{e(x['gate'])}</td><td class='wrap {'ok' if x['approved'] else 'bad'}'>"
            f"{'auto (not needed)' if x['auto'] else e(x['answer'][:120])}</td></tr>" for x in d["approvals"]) + "</table>")
    else:
        out.append("<div class=empty>No approvals recorded yet.</div>")
    out.append("</div><div class=panel><h2>Finished workflows</h2>")
    if d["finished"]:
        out.append("<table><tr><th>Ended</th><th>Workflow</th><th>Outcome</th></tr>" + "".join(
            f"<tr><td>{e(f['ended'][:16].replace('T', ' '))}</td><td>{e(f['title'])}{' · ' + e(f['req']) if f['req'] else ''}</td>"
            f"<td class={'ok' if f['outcome'] == 'completed' else 'bad'}>{e(f['outcome'])}</td></tr>" for f in d["finished"]) + "</table>")
    else:
        out.append("<div class=empty>None yet.</div>")
    out.append("</div></div>")
    peak = max([v for _, v in d["tokens_by_day"]] + [1])
    out.append("<div class=grid><div class=panel><h2>Tokens per day (last 14 days)</h2><div class=cols>" + "".join(
        f"<div title='{e(day)}: {fmt(v)}' style='height:{max(1, round(v / peak * 100))}%'></div>" for day, v in d["tokens_by_day"])
        + f"</div><div class=days><span>{e(d['tokens_by_day'][0][0][5:])}</span><span>{e(d['tokens_by_day'][-1][0][5:])}</span></div></div>")

    def bars(title, items):
        if not items:
            return f"<div class=panel><h2>{title}</h2><div class=empty>No token use recorded yet.</div></div>"
        top = max(v for _, v in items) or 1
        return (f"<div class=panel><h2>{title}</h2>" + "".join(
            f"<div class=bar><span>{e(n)}</span><i style='width:{max(1, round(v / top * 60))}%'></i><em>{fmt(v)}</em></div>"
            for n, v in items) + "</div>")
    out.append(bars("Tokens by requirement", d["tokens_by_req"]) + "</div>")
    out.append("<div class=grid>" + bars("Tokens by workflow", d["tokens_by_workflow"]))
    out.append("<div class=panel><h2>Recent activity</h2>")
    if d["log"]:
        out.append("<table><tr><th>When</th><th>Req</th><th>What</th><th>Who</th></tr>" + "".join(
            f"<tr><td>{e((x.get('ts') or x.get('timestamp') or '')[:16].replace('T', ' '))}</td><td>{e(x.get('req', ''))}</td>"
            f"<td class=wrap>{e(x.get('event', ''))} {e(x.get('file') or x.get('ac') or x.get('status') or '')}</td>"
            f"<td title='{e(x.get('user', ''))}'>{e((x.get('user') or '').split('@')[0])}</td></tr>" for x in d["log"]) + "</table>")
    else:
        out.append("<div class=empty>Nothing logged yet.</div>")
    out.append("</div></div>")
    out.append("<script>var q=document.getElementById('q');if(q)q.addEventListener('input',function(){var v=q.value.toLowerCase();"
               "document.querySelectorAll('#reqs tr[data-q]').forEach(function(r){r.style.display=r.dataset.q.indexOf(v)>-1?'':'none'})})"
               "</script></main></body></html>")
    return "".join(out)


def ignore(k, rel):
    gi = os.path.join(k.ROOT, ".gitignore")
    lines = open(gi).read().splitlines() if os.path.exists(gi) else []
    if rel not in lines:
        with open(gi, "a") as f:
            f.write(("\n" if lines and lines[-1] else "") + rel + "\n")


def cmd(k, a):
    if not os.path.isdir(k.SDLC):
        raise SystemExit(f"This repo is not set up yet (no .sdlc/). Type /sdlc in Claude Code first.")
    if not a.serve:
        out = a.out or os.path.join(k.SDLC, "dashboard.html")
        if not a.out:
            ignore(k, ".sdlc/dashboard.html")
        with open(out, "w") as f:
            f.write(render(collect(k)))
        print(f"Dashboard: {os.path.abspath(out)}")
        if a.open:
            webbrowser.open("file://" + os.path.abspath(out))
        return

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *x):
            pass

        def do_GET(self):
            if self.path.split("?")[0] == "/data.json":
                body, ctype = json.dumps(collect(k), default=str).encode(), "application/json"
            elif self.path.split("?")[0] in ("/", "/index.html"):
                body, ctype = render(collect(k), refresh=15).encode(), "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), H)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"Dashboard at {url} (Ctrl+C to stop)", flush=True)
    if a.open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
