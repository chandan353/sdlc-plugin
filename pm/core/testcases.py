"""Written test cases per requirement: .sdlc/testcases/<REQ>.md, a table a reviewer or QA can read before any code.

One row per test case: which acceptance criterion it proves, its type (positive, negative, edge, regression), the
steps, the expected result, and the automated test that covers it (a scenario id such as S1, a test name, or
`manual`). `sdlc testcases new|check|show`; the workflow check `testcases_written`, `sdlc ship` and the CI PR check
all use `check()` below, so the rule is the same in every tool.
"""
import os
import re

TYPES = ("positive", "negative", "edge", "regression")
COLUMNS = ("ID", "Criterion", "Type", "Steps", "Expected result", "Automated test")
EMPTY = re.compile(r"^\s*(\.\.\.|TODO\b.*|-|)\s*$", re.I)


def path(k, rid):
    return os.path.join(k.SDLC, "testcases", f"{rid}.md")


def real_acs(req):
    return [a for a in (req.acs if req else []) if a["text"].strip(" .") not in ("", "...")]


def template(req):
    rows = [f"| TC{i} | {a['id']} | positive | ... | ... | ... |" for i, a in enumerate(real_acs(req), 1)]
    n = len(rows) + 1
    rows.append(f"| TC{n} | {real_acs(req)[0]['id'] if real_acs(req) else 'AC1'} | negative | ... | ... | ... |")
    return (f"# Test cases: {req.id} {req.title}\n\n"
            "<!-- One row per test case. Type: positive, negative, edge or regression. Criterion: the AC it proves.\n"
            "     Steps and Expected result in plain words a reviewer or QA can follow. Automated test: the scenario\n"
            "     id (S1), the test name, or `manual`. Cover every acceptance criterion and at least one negative or\n"
            "     edge case. -->\n\n"
            "| " + " | ".join(COLUMNS) + " |\n|" + " --- |" * len(COLUMNS) + "\n" + "\n".join(rows) + "\n")


def parse(text):
    """Rows of the first table whose header starts with ID, as dicts keyed by the lower-cased column name."""
    rows, header = [], None
    for line in (text or "").splitlines():
        s = line.strip()
        if not s.startswith("|"):
            if header and rows:
                break
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if header is None:
            if cells and cells[0].lower() == "id":
                header = [c.lower() for c in cells]
            continue
        if all(re.match(r"^:?-{2,}:?$", c) for c in cells if c):
            continue
        rows.append({header[i]: (cells[i] if i < len(cells) else "") for i in range(len(header))})
    return rows


def check(rows, ac_ids, require_negative=True):
    """Return (ok, problems, summary)."""
    problems = []
    if not rows:
        return False, ["no test cases written"], "0 test cases"
    for r in rows:
        rid = r.get("id") or "?"
        typ = (r.get("type") or "").lower()
        if typ not in TYPES:
            problems.append(f"{rid}: type must be one of {', '.join(TYPES)}")
        for col in ("steps", "expected result"):
            if EMPTY.match(r.get(col, "")):
                problems.append(f"{rid}: {col} is empty")
    covered = {a for r in rows for a in re.findall(r"AC[\w.-]*", r.get("criterion", ""))}
    missing = [a for a in ac_ids if a not in covered]
    if missing:
        problems.append(f"no test case for {', '.join(missing)}")
    types = {(r.get("type") or "").lower() for r in rows}
    if require_negative and not types & {"negative", "edge", "regression"}:
        problems.append("add at least one negative, edge or regression case")
    counts = {t: sum(1 for r in rows if (r.get("type") or "").lower() == t) for t in TYPES}
    summary = f"{len(rows)} test cases (" + ", ".join(f"{n} {t}" for t, n in counts.items() if n) + ")"
    return not problems, problems, summary


def check_req(k, req, cfg=None):
    cfg = cfg or k.config()
    p = path(k, req.id)
    if not os.path.exists(p):
        return False, [f"{k.rel(p)} is missing (`{k.TOOL} testcases new {req.id}`)"], "no test cases"
    with open(p) as f:
        rows = parse(f.read())
    return check(rows, [a["id"] for a in real_acs(req)], cfg.get("require_negative_test_case", True))


def required(req, cfg):
    return cfg.get("require_test_cases", True) and (req.meta.get("type") or "") not in ("docs", "chore", "spike", "release", "refactor")


def table(k, req):
    p = path(k, req.id)
    if not os.path.exists(p):
        return ""
    with open(p) as f:
        text = f.read()
    lines = [l for l in text.splitlines() if l.strip().startswith("|")]
    return "\n".join(lines)


def cmd(k, a):
    req = k.need_req(a.req)
    p = path(k, req.id)
    if a.action == "new":
        if os.path.exists(p) and not a.force:
            print(f"{k.rel(p)} already exists (use --force to start again)")
        else:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(template(req))
            k.log_event(req.id, {"event": "testcases_created", "file": k.rel(p)})
            print(f"Wrote {k.rel(p)}: one row per acceptance criterion plus a negative case. Fill in the steps and "
                  f"expected results, add edge cases, then `{k.TOOL} testcases check {req.id}`.")
        return
    if a.action == "show":
        print(table(k, req) or f"No test cases yet: `{k.TOOL} testcases new {req.id}`")
        return
    ok, problems, summary = check_req(k, req)
    print(f"{req.id}: {summary}" + ("" if ok else "\n  - " + "\n  - ".join(problems)))
    raise SystemExit(0 if ok else 1)


def add_parser(sub, k):
    s = sub.add_parser("testcases", help="written test cases per requirement: new | check | show")
    s.add_argument("action", choices=["new", "check", "show"])
    s.add_argument("req", nargs="?")
    s.add_argument("--force", action="store_true", help="new: overwrite an existing file")
    s.set_defaults(fn=lambda a: cmd(k, a))
