"""Pre-start pack for the SDLC kit: a code index, file cards and a context builder, so a small local model can
work on a large project without reading it whole. Standard library only.

    sdlc prepare scan [--write-ignore]     files that will be indexed, and an ignore list to approve
    sdlc prepare index [--embed hash|ollama:MODEL|openai:URL#MODEL] [--full]
    sdlc prepare search "QUERY" [-k 8] [--json]
    sdlc prepare cards [--missing|--stale|--todo|--all] [--limit N]
    sdlc prepare card PATH... [--write]    a file card skeleton (functions with line ranges, imports, users, tests)
    sdlc prepare context "TASK" [--budget 8000] [--files A B C]
    sdlc prepare selftest                  run the questions in .sdlc/pack/selftest.md through search
    sdlc prepare status [--check cards|modules|index|selftest|all]
    sdlc prepare update                    re-index changed files and list the cards they made stale

Layout. Per repo (each workspace repo, or the project root):
    .sdlc/pack/ignore            globs never indexed (one per line, # comments)
    .sdlc/pack/files/<path>.md   one card per source file; `source:` holds the file's hash when the card was written
    .sdlc/pack/modules/<dir>.md  one summary per folder
At the project root:
    .sdlc/pack/contracts/ recipes/ selftest.md mismatches.md
    .sdlc/pack/index/            the search index (SQLite: chunks, keyword index, vectors). Local, not committed.
"""
import array
import ast
import fnmatch
import hashlib
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import urllib.request

PACK = os.path.join(".sdlc", "pack")
CODE_EXT = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".py", ".go", ".java", ".kt", ".rb", ".php", ".cs",
            ".c", ".h", ".cc", ".cpp", ".hpp", ".rs", ".swift", ".vue", ".svelte", ".sql", ".prisma", ".graphql"}
TEXT_EXT = {".md", ".json", ".yml", ".yaml", ".toml", ".css", ".scss", ".html", ".sh", ".feature"}
DEFAULT_IGNORE = [
    "node_modules/**", "**/node_modules/**", "dist/**", "build/**", ".next/**", "out/**", "coverage/**",
    ".expo/**", "android/**", "ios/**", "vendor/**", "__pycache__/**", "**/__pycache__/**", ".venv/**", "venv/**",
    ".git/**", ".sdlc/**", ".claude/**", ".github/**", "logs/**", "*.log", "**/*.log",
    ".env", ".env.*", "**/.env", "**/.env.*", "*.lock", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
    "*.min.js", "**/*.min.js", "*.map", "**/*.map", "*.tsbuildinfo", "**/._*", "._*",
]
MAX_FILE = 200_000          # bytes; bigger files are listed but not indexed
CHUNK_MAX = 120             # lines; longer declarations are split
WINDOW = 60                 # lines per chunk for files without a parser
DIM = 512                   # hash embedding size


# ------------------------------------------------------------------- files

def repos(k):
    """[(name, abs_dir, prefix)] -- prefix makes paths unique across workspace repos."""
    ws = k.workspace_repos(k.config())
    if ws:
        return [(r["name"], r["abs"], r["path"].rstrip("/") + "/") for r in ws]
    return [(".", k.ROOT, "")]


def read_ignore(d):
    p = os.path.join(d, PACK, "ignore")
    extra = []
    if os.path.exists(p):
        for line in open(p):
            line = line.split("#", 1)[0].strip()
            if line:
                extra.append(line)
    return DEFAULT_IGNORE + extra


def ignored(path, globs):
    for g in globs:
        if fnmatch.fnmatch(path, g) or (g.endswith("/**") and (path + "/").startswith(g[:-2])):
            return True
    return False


def list_files(d):
    try:
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=d, capture_output=True,
                             text=True, timeout=60)
        if out.returncode == 0 and out.stdout.strip():
            return sorted(set(out.stdout.splitlines()))
    except Exception:
        pass
    files = []
    for base, dirs, names in os.walk(d):
        dirs[:] = [x for x in dirs if x not in (".git", "node_modules", ".next", "dist", "build", ".venv")]
        for n in names:
            files.append(os.path.relpath(os.path.join(base, n), d))
    return sorted(files)


def kind_of(path):
    ext = os.path.splitext(path)[1].lower()
    return "code" if ext in CODE_EXT else "text" if ext in TEXT_EXT else None


def source_files(d):
    """Files the index covers: code and text, not ignored, not too big."""
    globs = read_ignore(d)
    out = []
    for f in list_files(d):
        if ignored(f, globs) or not kind_of(f):
            continue
        p = os.path.join(d, f)
        try:
            if os.path.getsize(p) <= MAX_FILE:
                out.append(f)
        except OSError:
            pass
    return out


def file_hash(p):
    with open(p, "rb") as f:
        data = f.read()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()     # same as `git hash-object`


# ------------------------------------------------------------------ chunks

JS_DECL = [
    (re.compile(r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)"), "function"),
    (re.compile(r"^(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)"), "class"),
    (re.compile(r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=>"), "function"),
    (re.compile(r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?function"), "function"),
    (re.compile(r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:React\.)?(?:memo|forwardRef|styled|createContext)\b"), "component"),
    (re.compile(r"^(?:export\s+)?(?:declare\s+)?(?:interface|type|enum)\s+([A-Za-z_$][\w$]*)"), "type"),
    (re.compile(r"^(?:exports|module\.exports)\.([A-Za-z_$][\w$]*)\s*="), "function"),
    (re.compile(r"^\s{0,4}(?:router|app|r)\.(get|post|put|patch|delete|all)\(\s*['\"`]([^'\"`]+)"), "route"),
]
JS_METHOD = re.compile(r"^\s{2,4}(?:static\s+)?(?:async\s+)?(?:get\s+|set\s+)?\*?([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{")
NOT_METHODS = {"if", "for", "while", "switch", "catch", "return", "function"}
PY_KINDS = {ast.FunctionDef: "function", ast.AsyncFunctionDef: "function", ast.ClassDef: "class"}


def chunk_file(path, text):
    """[(name, kind, start, end)] with 1-based inclusive line numbers."""
    lines = text.splitlines()
    n = len(lines)
    if not n:
        return []
    ext = os.path.splitext(path)[1].lower()
    marks = []
    if ext == ".py":
        try:
            tree = ast.parse(text)
            for node in tree.body:
                t = PY_KINDS.get(type(node))
                if t:
                    start = min([node.lineno] + [x.lineno for x in getattr(node, "decorator_list", [])])
                    marks.append((node.name, t, start, node.end_lineno))
        except SyntaxError:
            pass
        spans = marks
    elif ext in (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".vue", ".svelte"):
        for i, line in enumerate(lines, 1):
            for rx, t in JS_DECL:
                m = rx.match(line)
                if m:
                    name = f"{m.group(1).upper()} {m.group(2)}" if t == "route" else m.group(1)
                    marks.append((name, t, i))
                    break
        spans = []
        for j, (name, t, start) in enumerate(marks):
            end = marks[j + 1][2] - 1 if j + 1 < len(marks) else n
            while end > start and not lines[end - 1].strip():
                end -= 1
            if t == "class":        # one chunk per method, so a big class doesn't become one blob
                methods = [(m.group(1), i) for i in range(start + 1, end + 1)
                           for m in [JS_METHOD.match(lines[i - 1])] if m and m.group(1) not in NOT_METHODS]
                if methods:
                    spans.append((name, "class", start, methods[0][1] - 1))
                    for mj, (mname, ms) in enumerate(methods):
                        me = methods[mj + 1][1] - 1 if mj + 1 < len(methods) else end
                        while me > ms and not lines[me - 1].strip():
                            me -= 1
                        spans.append((f"{name}.{mname}", "method", ms, me))
                    continue
            spans.append((name, t, start, end))
    elif ext == ".prisma":
        for i, line in enumerate(lines, 1):
            m = re.match(r"^(model|enum|generator|datasource)\s+(\w+)", line)
            if m:
                marks.append((m.group(2), m.group(1), i))
        spans = [(nm, t, s, (marks[j + 1][2] - 1 if j + 1 < len(marks) else n)) for j, (nm, t, s) in enumerate(marks)]
    else:
        spans = []
    if spans:
        first = spans[0][2]
        if first > 1 and any(l.strip() for l in lines[:first - 1]):
            spans.insert(0, ("(top of file)", "header", 1, first - 1))
    else:
        spans = [(f"lines {s}-{min(s + WINDOW - 1, n)}", "window", s, min(s + WINDOW - 1, n))
                 for s in range(1, n + 1, WINDOW)]
    out = []
    for name, t, s, e in spans:          # split very long declarations so one chunk fits a small context
        if e - s + 1 <= CHUNK_MAX:
            out.append((name, t, s, e))
        else:
            for part, ps in enumerate(range(s, e + 1, CHUNK_MAX), 1):
                out.append((f"{name} (part {part})", t, ps, min(ps + CHUNK_MAX - 1, e)))
    return out


IMPORT_RX = [re.compile(r"""require\(\s*['"]([^'"]+)['"]\s*\)"""),
             re.compile(r"""(?:import|export)\s[^'"]*?from\s*['"]([^'"]+)['"]"""),
             re.compile(r"""import\(\s*['"]([^'"]+)['"]\s*\)"""),
             re.compile(r"""^\s*import\s+['"]([^'"]+)['"]""", re.M)]
RESOLVE_EXT = ["", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".json", "/index.js", "/index.ts", "/index.tsx"]


def imports_of(path, text, known):
    """Repo-relative paths of local files this file imports (relative paths and the common @/ alias)."""
    out = set()
    if path.endswith(".py"):
        base = os.path.dirname(path)
        for m in re.finditer(r"^\s*from\s+(\.+)([\w.]*)\s+import|^\s*(?:from|import)\s+([\w.]+)", text, re.M):
            if m.group(1):
                d = base
                for _ in range(len(m.group(1)) - 1):
                    d = os.path.dirname(d)
                mod = os.path.join(d, *m.group(2).split(".")) if m.group(2) else d
            else:
                mod = os.path.join(*m.group(3).split("."))
            for cand in (mod + ".py", os.path.join(mod, "__init__.py")):
                cand = os.path.normpath(cand)
                if cand in known:
                    out.add(cand)
        return out
    for rx in IMPORT_RX:
        for spec in rx.findall(text):
            if spec.startswith("."):
                base = os.path.normpath(os.path.join(os.path.dirname(path), spec))
            elif spec.startswith("@/") or spec.startswith("~/"):
                base = os.path.normpath(spec[2:])
            else:
                continue
            for ext in RESOLVE_EXT:
                for root in ("", "src/"):
                    cand = os.path.normpath(root + base + ext)
                    if cand in known:
                        out.add(cand)
                        break
                else:
                    continue
                break
    return out


# ---------------------------------------------------------------- secrets

SECRET_RX = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|xox[abpr]-[A-Za-z0-9-]{10,}|"
               r"rzp_(?:live|test)_[A-Za-z0-9]{8,}|AIza[0-9A-Za-z_-]{30,}|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"),
    re.compile(r"(?i)((?:secret|token|password|passwd|api_?key|private_?key|access_?key)[\w-]*['\"]?\s*[:=]\s*)(['\"])([^'\"\s]{6,})\2"),
]


def redact(text):
    """Mask secrets before text is embedded or put in a prompt."""
    text = SECRET_RX[0].sub("[REDACTED PRIVATE KEY]", text)
    text = SECRET_RX[1].sub("[REDACTED]", text)
    return SECRET_RX[2].sub(lambda m: m.group(1) + m.group(2) + "[REDACTED]" + m.group(2), text)


# -------------------------------------------------------------- embeddings

WORD_RX = re.compile(r"[A-Za-z][a-z]+|[A-Z]+(?![a-z])|\d+")


def stem(w):
    for suf in ("ings", "ing", "ies", "es", "ed", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[:-len(suf)] + ("y" if suf == "ies" else "")
    return w


STOP = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are", "be", "it", "this", "that", "where",
        "what", "which", "how", "do", "does", "we", "our", "when", "with", "from", "by", "at", "as", "get", "set"}


def words(text, stop=False):
    """Identifier-aware, stemmed words: sendInvoiceEmails -> send invoice email; GSTIN stays one word."""
    out = []
    for tok in re.findall(r"[A-Za-z_$][\w$]*|\d+", text):
        parts = [stem(p.lower()) for p in WORD_RX.findall(tok)] or [tok.lower()]
        out.extend(parts)
        if len(parts) > 1:
            out.append(tok.lower())
    return [w for w in out if w not in STOP] if stop else out


def hash_embed(text):
    v = [0.0] * DIM
    ws = words(text)
    counts = {}
    for i, w in enumerate(ws):
        counts[w] = counts.get(w, 0) + 1
        if i + 1 < len(ws):
            bg = w + "_" + ws[i + 1]
            counts[bg] = counts.get(bg, 0) + 0.5
    for w, c in counts.items():
        h = int.from_bytes(hashlib.md5(w.encode()).digest()[:8], "little")
        v[h % DIM] += (1.0 if (h >> 32) & 1 else -1.0) * (1 + math.log(c))
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]


def http_embed(spec, texts):
    """ollama:MODEL (http://localhost:11434) or openai:URL#MODEL (llama-server, any /v1/embeddings)."""
    kind, rest = spec.split(":", 1)
    if kind == "ollama":
        url, model = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/") + "/api/embed", rest
        body = {"model": model, "input": texts}
    else:
        url, model = rest.split("#", 1) if "#" in rest else (rest, "")
        url = url.rstrip("/") + ("/embeddings" if url.rstrip("/").endswith("/v1") else "/v1/embeddings")
        body = {"model": model, "input": texts}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.load(r)
    vecs = data.get("embeddings") or [d["embedding"] for d in data.get("data", [])]
    out = []
    for v in vecs:
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        out.append([x / norm for x in v])
    return out


def embed(spec, texts):
    if spec == "hash":
        return [hash_embed(t) for t in texts]
    out = []
    for i in range(0, len(texts), 32):
        out.extend(http_embed(spec, texts[i:i + 32]))
    return out


def pack_vec(v):
    return array.array("f", v).tobytes()


def unpack_vec(b):
    a = array.array("f")
    a.frombytes(b)
    return a


# ------------------------------------------------------------------- index

def index_path(k):
    return os.path.join(k.ROOT, PACK, "index", "index.sqlite")


def connect(k, create=False):
    p = index_path(k)
    if not create and not os.path.exists(p):
        return None
    os.makedirs(os.path.dirname(p), exist_ok=True)
    gi = os.path.join(k.ROOT, PACK, ".gitignore")
    if not os.path.exists(gi):
        with open(gi, "w") as f:
            f.write("index/\n")
    db = sqlite3.connect(p)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, hash TEXT, kind TEXT, lines INTEGER);
        CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, path TEXT, name TEXT, kind TEXT,
                                          start INTEGER, end INTEGER, source TEXT, vec BLOB);
        CREATE INDEX IF NOT EXISTS chunks_path ON chunks(path);
        CREATE TABLE IF NOT EXISTS edges(src TEXT, dst TEXT);
        CREATE INDEX IF NOT EXISTS edges_src ON edges(src);
        CREATE INDEX IF NOT EXISTS edges_dst ON edges(dst);
        CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(terms, tokenize='unicode61');
    """)
    return db


def meta(db, key, default=None):
    r = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def docs_to_index(k):
    """Pack docs that are searchable too: cards, module summaries, recipes, contracts, project docs."""
    out = []
    for name, d, prefix in repos(k):
        base = os.path.join(d, PACK)
        for sub, src in (("files", "card"), ("modules", "module")):
            for root, _, names in os.walk(os.path.join(base, sub)):
                for n in names:
                    if n.endswith(".md"):
                        p = os.path.join(root, n)
                        out.append((os.path.relpath(p, k.ROOT), src))
    for sub in ("recipes", "contracts"):
        for root, _, names in os.walk(os.path.join(k.ROOT, PACK, sub)):
            for n in names:
                if n.endswith(".md"):
                    out.append((os.path.relpath(os.path.join(root, n), k.ROOT), sub[:-1]))
    for n in ("project.md", "architecture.md", "glossary.md", "conventions.md", "testing.md", "data-model.md"):
        for name, d, prefix in repos(k) + ([(".", k.ROOT, "")] if repos(k)[0][2] else []):
            p = os.path.join(d, ".sdlc", n)
            if os.path.exists(p):
                out.append((os.path.relpath(p, k.ROOT), "doc"))
    return sorted(set(out))


def md_sections(text):
    """Split Markdown into (heading, start, end) sections, at most CHUNK_MAX lines each."""
    lines = text.splitlines()
    marks = [i for i, l in enumerate(lines, 1) if re.match(r"^#{1,3}\s", l)] or [1]
    if marks[0] != 1:
        marks.insert(0, 1)
    out = []
    for j, s in enumerate(marks):
        e = (marks[j + 1] - 1) if j + 1 < len(marks) else len(lines)
        title = lines[s - 1].lstrip("# ").strip() if lines else ""
        for ps in range(s, e + 1, CHUNK_MAX):
            out.append((title or "(top)", ps, min(ps + CHUNK_MAX - 1, e)))
    return out


def build_index(k, spec=None, full=False, quiet=False):
    db = connect(k, create=True)
    old_spec = meta(db, "embed")
    spec = spec or old_spec or "hash"
    if old_spec and old_spec != spec:
        full = True          # vectors from two models can't be compared
    if full:
        db.executescript("DELETE FROM files; DELETE FROM chunks; DELETE FROM edges; DELETE FROM fts;")
    db.execute("INSERT OR REPLACE INTO meta VALUES('embed', ?)", (spec,))
    wanted = {}
    for name, d, prefix in repos(k):
        for f in source_files(d):
            wanted[prefix + f] = (os.path.join(d, f), kind_of(f))
    for rel_doc, src in docs_to_index(k):
        wanted[rel_doc] = (os.path.join(k.ROOT, rel_doc), src)
    have = dict(db.execute("SELECT path, hash FROM files").fetchall())
    removed = [p for p in have if p not in wanted]
    changed, todo = [], []
    for p, (absp, kind) in wanted.items():
        h = file_hash(absp)
        if have.get(p) != h:
            changed.append(p)
            todo.append((p, absp, kind, h))
    for p in removed + changed:
        db.execute("DELETE FROM fts WHERE rowid IN (SELECT id FROM chunks WHERE path=?)", (p,))
        db.execute("DELETE FROM chunks WHERE path=?", (p,))
        db.execute("DELETE FROM edges WHERE src=?", (p,))
        db.execute("DELETE FROM files WHERE path=?", (p,))
    known = set(wanted)
    rows = []
    for p, absp, kind, h in todo:
        try:
            text = open(absp, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        lines = text.splitlines()
        db.execute("INSERT INTO files VALUES(?,?,?,?)", (p, h, kind, len(lines)))
        if kind in ("code", "text"):
            prefix = next((pr for _, _, pr in repos(k) if pr and p.startswith(pr)), "")
            local = p[len(prefix):]
            spans = chunk_file(local, text) if kind == "code" else [(t, "section" if p.endswith(".md") else "window", s, e)
                                                                     for t, s, e in (md_sections(text) if p.endswith(".md") else [(f"lines {s}-{min(s + WINDOW - 1, len(lines))}", s, min(s + WINDOW - 1, len(lines))) for s in range(1, len(lines) + 1, WINDOW)])]
            for dst in imports_of(local, text, {x[len(prefix):] for x in known if x.startswith(prefix)}):
                db.execute("INSERT INTO edges VALUES(?,?)", (p, prefix + dst))
            src = "code"
        else:
            spans = [(t, "section", s, e) for t, s, e in md_sections(text)]
            src = kind
        for name, t, s, e in spans:
            body = "\n".join(lines[s - 1:e])
            if body.strip():
                rows.append((p, name, t, s, e, src, body))
    texts = [f"{p} {name}\n{body}" for p, name, t, s, e, src, body in rows]
    vecs = embed(spec, [redact(t) for t in texts]) if texts else []
    for (p, name, t, s, e, src, body), v, text in zip(rows, vecs, texts):
        cur = db.execute("INSERT INTO chunks(path,name,kind,start,end,source,vec) VALUES(?,?,?,?,?,?,?)",
                         (p, name, t, s, e, src, pack_vec(v)))
        db.execute("INSERT INTO fts(rowid, terms) VALUES(?, ?)", (cur.lastrowid, " ".join(words(text))))
    import datetime as dt
    db.execute("INSERT OR REPLACE INTO meta VALUES('built', ?)", (dt.datetime.now().isoformat(timespec="seconds"),))
    db.commit()
    total = db.execute("SELECT COUNT(*), COUNT(DISTINCT path) FROM chunks").fetchone()
    db.close()
    if not quiet:
        print(f"Index: {total[1]} files, {total[0]} chunks (embeddings: {spec}). "
              f"Updated {len(changed)} file(s), removed {len(removed)}.")
    return changed, removed


# ------------------------------------------------------------------ search

def card_target(path):
    """.sdlc/pack/files/src/x.js.md (or backend/.sdlc/pack/files/...) -> the source path it describes."""
    m = re.match(r"^(.*?)\.sdlc/pack/files/(.+)\.md$", path)
    return (m.group(1) + m.group(2)) if m else None


def search(k, query, top=8):
    db = connect(k)
    if db is None:
        sys.exit("No index yet. Run `sdlc prepare index` first.")
    spec = meta(db, "embed", "hash")
    rows = db.execute("SELECT id, path, name, kind, start, end, source, vec FROM chunks").fetchall()
    by_id = {r[0]: r for r in rows}
    lists = {}
    # 1. symbols: chunk names whose words match the query's words (exact identifiers first)
    sym = []
    raw = {t.lower() for t in re.findall(r"[A-Za-z_$][\w$]*", query) if len(t) > 2}
    qset = set(words(query, stop=True))
    for r in rows:
        if r[6] != "code" or r[3] in ("header", "window"):
            continue
        base = re.sub(r"\s*\(part \d+\)$", "", r[2]).lower()
        nw = set(words(base, stop=True)) - {base}
        overlap = len(nw & qset)
        if base in raw:
            sym.append((-10, r[0]))
        elif nw and overlap >= min(2, len(nw)):
            sym.append((-overlap / len(nw) - overlap, r[0]))
    lists["symbol"] = [cid for _, cid in sorted(sym)][:50]
    # 2. keywords (BM25 over identifier-split words)
    q = " OR ".join(f'"{w}"' for w in dict.fromkeys(words(query, stop=True)) if len(w) > 1)
    lists["keyword"] = [cid for (cid,) in db.execute(
        "SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY bm25(fts) LIMIT 50", (q,)).fetchall()] if q else []
    # 3. vectors
    qv = embed(spec, [query])[0]
    scored = []
    for r in rows:
        v = unpack_vec(r[7])
        if len(v) == len(qv):
            scored.append((sum(a * b for a, b in zip(qv, v)), r[0]))
    scored.sort(reverse=True)
    lists["vector"] = [cid for _, cid in scored[:50]]
    # reciprocal rank fusion, then group by source file (a card's hit counts for the file it describes)
    fused = {}
    why = {}
    for name, ids in lists.items():
        for rank, cid in enumerate(ids):
            fused[cid] = fused.get(cid, 0) + 1.0 / (60 + rank)
            why.setdefault(cid, set()).add(name[0])
    files = {}
    for cid, score in fused.items():
        r = by_id[cid]
        target = card_target(r[1]) or r[1]
        f = files.setdefault(target, {"path": target, "score": 0.0, "scores": [], "chunks": [], "via": set()})
        f["scores"].append(score * (1.2 if r[6] in ("card", "module") else 1.0))
        f["via"] |= why[cid] | ({"c"} if r[6] == "card" else set())
        if r[6] == "code" or target == r[1]:
            f["chunks"].append({"name": r[2], "kind": r[3], "start": r[4], "end": r[5], "score": round(score, 4)})
    for f in files.values():     # the best chunk decides; more hits help a little (big files don't win by size)
        sc = sorted(f.pop("scores"), reverse=True)
        f["score"] = sc[0] + 0.25 * sum(sc[1:4])
    ranked = sorted(files.values(), key=lambda f: -f["score"])[:top]
    for f in ranked:
        f["chunks"] = sorted(f["chunks"], key=lambda c: -c["score"])[:3]
        f["via"] = "".join(sorted(f["via"]))
        f["score"] = round(f["score"], 4)
        f["imports"] = [d for (d,) in db.execute("SELECT dst FROM edges WHERE src=?", (f["path"],))]
        f["used_by"] = [s for (s,) in db.execute("SELECT src FROM edges WHERE dst=?", (f["path"],))]
    db.close()
    return ranked


# ------------------------------------------------------------------- cards

def split_repo(k, path):
    """root-relative path -> (repo dir, prefix, repo-relative path)."""
    for name, d, prefix in repos(k):
        if prefix and path.startswith(prefix):
            return d, prefix, path[len(prefix):]
    return k.ROOT, "", path


def card_path(k, path):
    d, prefix, local = split_repo(k, path)
    return os.path.join(d, PACK, "files", local + ".md")


def read_card(p):
    if not os.path.exists(p):
        return None
    text = open(p).read()
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    fm = dict(re.findall(r"^(\w+):\s*(.*)$", m.group(1), re.M)) if m else {}
    return {"meta": fm, "text": text, "todo": len(re.findall(r"\bTODO\b", text))}


def all_sources(k):
    out = []
    for name, d, prefix in repos(k):
        out += [prefix + f for f in source_files(d) if kind_of(f) == "code"]
    return out


def card_state(k, path):
    d, prefix, local = split_repo(k, path)
    c = read_card(card_path(k, path))
    if c is None:
        return "missing", None
    if c["meta"].get("source") != file_hash(os.path.join(d, local)):
        return "stale", c
    return ("todo" if c["todo"] else "ok"), c


def tests_for(k, path, used_by):
    cfg = k.config()
    return sorted(u for u in used_by if k.is_test_path(split_repo(k, u)[2], cfg))


def card_skeleton(k, path, old=None):
    d, prefix, local = split_repo(k, path)
    text = open(os.path.join(d, local), encoding="utf-8", errors="replace").read()
    spans = [s for s in chunk_file(local, text) if s[1] != "header" and "(part " not in s[0]]
    db = connect(k)
    imports, used_by = [], []
    if db:
        imports = [x for (x,) in db.execute("SELECT dst FROM edges WHERE src=? ORDER BY dst", (path,))]
        used_by = [x for (x,) in db.execute("SELECT src FROM edges WHERE dst=? ORDER BY src", (path,))]
        db.close()
    keep = {}
    purpose = "TODO: one or two lines: what this file is for and where its logic sits."
    if old:
        for name, desc in re.findall(r"^- `([^`]+)` \(L\d+-\d+\):\s*(.*)$", old["text"], re.M):
            keep[name] = desc
        m = re.search(r"^Purpose:\s*(.+)$", old["text"], re.M)
        purpose = m.group(1) if m else purpose
    cfg = k.config()
    risk, _ = k.risk_tier([local], cfg)
    tests = tests_for(k, path, used_by)
    lines = ["---", f"file: {local}", f"source: {file_hash(os.path.join(d, local))}", f"risk: {risk}", "---",
             f"# {local}", "", f"Purpose: {purpose}", "", "## Functions"]
    lines += [f"- `{n}` (L{s}-{e}): {keep.get(n, 'TODO')}" for n, t, s, e in spans] or ["- (no top-level declarations)"]
    lines += ["", "## Depends on"] + ([f"- {x}" for x in imports] or ["- nothing local"])
    lines += ["", "## Used by"] + ([f"- {x}" for x in used_by if x not in tests] or ["- nothing found (entry point, or loaded by name)"])
    lines += ["", "## Tests"] + ([f"- {x}" for x in tests] or ["- none found"])
    lines += ["", "## Notes", "- " + (re.search(r"## Notes\n- (.*)", old["text"]).group(1)
                                    if old and re.search(r"## Notes\n- (.*)", old["text"]) else
                                    "TODO: gotchas a newcomer would miss, or 'none'.")]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ context

def est_tokens(text):
    return (len(text) + 3) // 4


def context(k, task, budget=8000, files=None):
    """The Markdown a small model gets for TASK: overview, glossary hits, cards, then code, inside BUDGET tokens."""
    parts, used = [], 0

    def add(title, body, limit=None):
        nonlocal used
        body = body.strip()
        if not body:
            return False
        if limit and est_tokens(body) > limit:
            body = body[:limit * 4].rsplit("\n", 1)[0] + "\n..."
        t = est_tokens(body) + 10
        if used + t > budget:
            return False
        parts.append(f"## {title}\n\n{body}\n")
        used += t
        return True

    proj = os.path.join(k.SDLC, "project.md")
    if os.path.exists(proj):
        add("Project", re.sub(r"<!--.*?-->", "", open(proj).read(), flags=re.S), 600)
    gl = os.path.join(k.SDLC, "glossary.md")
    if os.path.exists(gl):
        qw = set(words(task))
        hits = [l for l in open(gl).read().splitlines()
                if l.strip().startswith(("-", "|")) and qw & set(words(l.split(":")[0].split("|")[1] if "|" in l else l.split(":")[0]))]
        add("Glossary", "\n".join(hits), 300)
    if files:
        if len(files) > 3:
            sys.exit(f"Quick mode reads at most 3 files ({len(files)} given). Split the task, or run "
                     f"`sdlc prepare` so the assistant can use the pack.")
        hits = [{"path": f, "chunks": []} for f in files]
    else:
        hits = search(k, task, top=6)
    for h in hits[:4]:
        st, c = card_state(k, h["path"]) if os.path.exists(os.path.join(*split_repo(k, h["path"])[::2])) else ("missing", None)
        if c:
            add(f"Card: {h['path']}" + (" (stale: code changed since)" if st == "stale" else ""),
                re.sub(r"^---\n.*?\n---\n", "", c["text"], flags=re.S), 400)
    for h in hits[:4]:
        d, prefix, local = split_repo(k, h["path"])
        p = os.path.join(d, local)
        if not os.path.exists(p) or kind_of(local) != "code":
            continue
        lines = open(p, encoding="utf-8", errors="replace").read().splitlines()
        spans = [(c["start"], c["end"], c["name"]) for c in h["chunks"]] or [(1, len(lines), "whole file")]
        for s, e, name in spans:
            body = "\n".join(f"{i:>4} {lines[i - 1]}" for i in range(s, min(e, len(lines)) + 1))
            body = redact(body)
            if not add(f"{h['path']}:{s}-{e} ({name})", "```\n" + body + "\n```"):
                break
    head = f"# Context for: {task}\n\n(about {used} tokens of {budget})\n\n"
    return head + "\n".join(parts), used


# ------------------------------------------------------------------- scan

def scan(k, write=False):
    report = []
    for name, d, prefix in repos(k):
        allf = list_files(d)
        globs = read_ignore(d)
        kept = source_files(d)
        skipped_big = [f for f in allf if not ignored(f, globs) and kind_of(f)
                       and os.path.exists(os.path.join(d, f)) and os.path.getsize(os.path.join(d, f)) > MAX_FILE]
        other = [f for f in allf if not ignored(f, globs) and not kind_of(f)]
        # loose root scripts: code in the repo root that nothing imports and package.json doesn't name
        pkg = {}
        if os.path.exists(os.path.join(d, "package.json")):
            try:
                pkg = json.load(open(os.path.join(d, "package.json")))
            except ValueError:
                pkg = {}
        named = json.dumps(pkg)
        known = set(kept)
        imported = set()
        for f in kept:
            if kind_of(f) == "code":
                try:
                    imported |= imports_of(f, open(os.path.join(d, f), encoding="utf-8", errors="replace").read(), known)
                except OSError:
                    pass
        configs = re.compile(r"^(?:\w+\.config\.\w+|prisma\.config\.\w+|babel\.config\.js|metro\.config\.js|"
                             r"react-native\.config\.js|index\.(?:js|ts)|App\.tsx|app\.(?:js|ts)|server\.(?:js|ts)|"
                             r"next-env\.d\.ts)$")
        loose = [f for f in kept if "/" not in f and kind_of(f) == "code" and f not in imported
                 and f not in named and not configs.match(f)]
        by_dir = {}
        for f in kept:
            top = f.split("/", 1)[0] if "/" in f else "(root)"
            by_dir[top] = by_dir.get(top, 0) + 1
        report.append((name, d, kept, loose, skipped_big, other, by_dir))
        if write:
            p = os.path.join(d, PACK, "ignore")
            if not os.path.exists(p):
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w") as f:
                    f.write("# Paths the pre-start pack never indexes (globs, relative to this repo).\n"
                            "# Built-in defaults (node_modules, builds, .env, lock files, logs) always apply.\n"
                            "# Proposed by `sdlc prepare scan`; review and edit, then run `sdlc prepare index`.\n\n")
                    if loose:
                        f.write("# Loose scripts in the repo root: nothing imports them and package.json doesn't use them\n")
                        f.writelines(f"{x}\n" for x in loose)
    return report


# --------------------------------------------------------------------- CLI

def selftest_questions(k):
    p = os.path.join(k.ROOT, PACK, "selftest.md")
    if not os.path.exists(p):
        return []
    out = []
    for line in open(p):
        m = re.match(r"^\s*[-*]\s*(.+?)\s*->\s*(.+)$", line)
        if m:
            out.append((m.group(1), [x.strip().strip("`") for x in m.group(2).split(",") if x.strip()]))
    return out


def cmd_prepare(k, a):
    act = a.action
    if act == "scan":
        for name, d, kept, loose, big, other, by_dir in scan(k, write=a.write_ignore):
            print(f"{name if name != '.' else os.path.basename(k.ROOT)}: {len(kept)} files to index "
                  f"({', '.join(f'{x} {n}' for x, n in sorted(by_dir.items(), key=lambda i: -i[1])[:8])})")
            if loose:
                print(f"  loose root scripts to ignore ({len(loose)}): {', '.join(loose[:12])}{' ...' if len(loose) > 12 else ''}")
            if big:
                print(f"  too big to index (> {MAX_FILE // 1000} KB): {', '.join(big[:8])}")
            if other:
                print(f"  not code or text, skipped ({len(other)}): {', '.join(other[:8])}{' ...' if len(other) > 8 else ''}")
            if a.write_ignore:
                print(f"  ignore list: {os.path.relpath(os.path.join(d, PACK, 'ignore'), k.ROOT)}")
    elif act in ("index", "update"):
        changed, removed = build_index(k, a.embed, full=a.full)
        if act == "update":
            stale = [p for p in all_sources(k) if card_state(k, p)[0] == "stale"]
            if stale:
                print(f"Cards made stale by code changes ({len(stale)}): {', '.join(stale[:20])}")
                print("Refresh with `sdlc prepare card PATH --write`, then fill in any TODO.")
    elif act == "search":
        res = search(k, " ".join(a.args), top=a.k)
        if a.json:
            print(json.dumps(res, indent=2))
        for i, f in enumerate(res, 1):
            ch = "; ".join(f"{c['name']} L{c['start']}-{c['end']}" for c in f["chunks"])
            print(f"{i:>2}. {f['path']}  [{f['via']}]  {ch}")
        if not a.json:
            print("   (via: s symbol, k keyword, v vector, c card)")
    elif act == "cards":
        rows = [(p, card_state(k, p)[0]) for p in all_sources(k)]
        want = a.filter or "missing"
        pick = rows if want == "all" else [r for r in rows if r[1] == want]
        counts = {}
        for _, s in rows:
            counts[s] = counts.get(s, 0) + 1
        print(f"Cards: {len(rows)} source files -- " + ", ".join(f"{n} {s}" for s, n in sorted(counts.items())))
        for p, s in pick[:a.limit]:
            print(f"  {s:8} {p}")
        if len(pick) > a.limit:
            print(f"  ... {len(pick) - a.limit} more")
    elif act == "card":
        if not a.args:
            sys.exit("usage: sdlc prepare card PATH... [--write]")
        for path in a.args:
            path = os.path.relpath(os.path.abspath(path), k.ROOT) if os.path.exists(path) else path
            st, old = card_state(k, path)
            text = card_skeleton(k, path, old)
            if a.write:
                p = card_path(k, path)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w") as f:
                    f.write(text)
                n = text.count("TODO")
                print(f"{os.path.relpath(p, k.ROOT)}: {'written' if st == 'missing' else 'refreshed'}"
                      + (f", {n} TODO to fill in" if n else ""))
            else:
                print(text)
    elif act == "context":
        text, used = context(k, " ".join(a.args), budget=a.budget, files=a.files)
        print(text)
    elif act == "selftest":
        qs = selftest_questions(k)
        if not qs:
            sys.exit("No questions. Add lines like `- where is the invoice email sent? -> src/utils/mailer.js` to "
                     ".sdlc/pack/selftest.md")
        hit = 0
        for q, expect in qs:
            got = [f["path"] for f in search(k, q, top=5)]
            ok = any(any(g == e or g.endswith("/" + e) for g in got) for e in expect)
            hit += ok
            print(f"  [{'ok' if ok else 'MISS'}] {q}" + ("" if ok else f"  (expected {', '.join(expect)}; got {', '.join(got[:3])})"))
        score = hit / len(qs)
        os.makedirs(os.path.dirname(index_path(k)), exist_ok=True)
        with open(os.path.join(os.path.dirname(index_path(k)), "selftest.json"), "w") as f:
            json.dump({"score": score, "questions": len(qs)}, f)
        print(f"Self-test: {hit}/{len(qs)} found in the top 5 ({score:.0%}).")
    else:   # status
        st = status(k)
        for line in st["lines"]:
            print(line)
        if a.check:
            need = {"cards": ["cards"], "modules": ["modules"], "index": ["index"], "selftest": ["selftest"],
                    "all": ["cards", "modules", "index", "selftest"]}[a.check]
            bad = [n for n in need if not st["ok"][n]]
            if bad:
                sys.exit(f"Not ready: {', '.join(bad)}")
            print("Ready.")


def status(k):
    lines, ok = [], {}
    srcs = all_sources(k)
    counts = {}
    for p in srcs:
        s = card_state(k, p)[0]
        counts[s] = counts.get(s, 0) + 1
    lines.append(f"Source files: {len(srcs)}. Cards: {counts.get('ok', 0)} done, {counts.get('todo', 0)} with TODO, "
                 f"{counts.get('stale', 0)} stale, {counts.get('missing', 0)} missing.")
    ok["cards"] = bool(srcs) and counts.get("ok", 0) == len(srcs)
    dirs = set()
    mods = 0
    for name, d, prefix in repos(k):
        for f in source_files(d):
            if kind_of(f) == "code":
                dirs.add((d, os.path.dirname(f) or "(root)"))
    for d, sub in dirs:
        if os.path.exists(os.path.join(d, PACK, "modules", (sub if sub != "(root)" else "root") + ".md")):
            mods += 1
    lines.append(f"Module summaries: {mods} of {len(dirs)} folders.")
    ok["modules"] = mods == len(dirs)
    db = connect(k)
    if db:
        n = db.execute("SELECT COUNT(*), COUNT(DISTINCT path) FROM chunks").fetchone()
        built = meta(db, "built", "?")
        idx = dict(db.execute("SELECT path, hash FROM files").fetchall())
        db.close()
        behind = 0
        for name, d, prefix in repos(k):
            for f in source_files(d):
                if idx.get(prefix + f) != file_hash(os.path.join(d, f)):
                    behind += 1
        lines.append(f"Index: {n[1]} files, {n[0]} chunks, built {built}"
                     + (f", {behind} file(s) changed since (run `sdlc prepare update`)" if behind else ", up to date."))
        ok["index"] = behind == 0
    else:
        lines.append("Index: not built (run `sdlc prepare index`).")
        ok["index"] = False
    stp = os.path.join(os.path.dirname(index_path(k)), "selftest.json")
    if os.path.exists(stp):
        s = json.load(open(stp))
        lines.append(f"Self-test: {s['score']:.0%} of {s['questions']} questions.")
        ok["selftest"] = s["score"] >= 0.8 and s["questions"] >= 5
    else:
        lines.append("Self-test: not run (`sdlc prepare selftest`).")
        ok["selftest"] = False
    extras = [x for x in ("contracts", "recipes") if os.path.isdir(os.path.join(k.ROOT, PACK, x))]
    lines.append("Pack docs: " + (", ".join(extras) if extras else "no contracts or recipes yet."))
    return {"lines": lines, "ok": ok}


def add_parser(sub, fn):
    s = sub.add_parser("prepare", help="pre-start pack: scan | index | search | cards | card | context | selftest | status | update")
    s.add_argument("action", choices=["scan", "index", "update", "search", "cards", "card", "context", "selftest", "status"])
    s.add_argument("args", nargs="*")
    s.add_argument("--write-ignore", action="store_true", help="scan: write .sdlc/pack/ignore if it doesn't exist")
    s.add_argument("--embed", help="hash (default, no model) | ollama:MODEL | openai:URL#MODEL")
    s.add_argument("--full", action="store_true", help="index: rebuild from scratch")
    s.add_argument("-k", type=int, default=8, help="search: number of files")
    s.add_argument("--json", action="store_true")
    s.add_argument("--missing", dest="filter", action="store_const", const="missing")
    s.add_argument("--stale", dest="filter", action="store_const", const="stale")
    s.add_argument("--todo", dest="filter", action="store_const", const="todo")
    s.add_argument("--all", dest="filter", action="store_const", const="all")
    s.add_argument("--limit", type=int, default=40)
    s.add_argument("--write", action="store_true", help="card: write or refresh the card file")
    s.add_argument("--budget", type=int, default=8000, help="context: token budget")
    s.add_argument("--files", nargs="+", help="context: quick mode, only these files (at most 3)")
    s.add_argument("--check", choices=["cards", "modules", "index", "selftest", "all"],
                   help="status: exit non-zero unless this part is ready")
    s.set_defaults(fn=fn)
