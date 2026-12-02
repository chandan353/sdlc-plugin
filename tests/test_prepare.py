"""Pre-start pack: scan, index, hybrid search, file cards, context builder, self-test, status."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDLC = os.path.join(PLUGIN, "core", "sdlc.py")
sys.path.insert(0, os.path.join(PLUGIN, "core"))
import pack  # noqa: E402

FILES = {
    "package.json": json.dumps({"name": "api", "main": "src/index.js", "scripts": {"test": "jest"}}),
    "src/index.js": "const express = require('express');\nconst orders = require('./routes/orderRoutes');\n"
                    "const app = express();\napp.use('/api/orders', orders);\nmodule.exports = app;\n",
    "src/routes/orderRoutes.js": "const router = require('express').Router();\n"
                                 "const { sendInvoiceEmail } = require('../utils/mailer');\n\n"
                                 "router.post('/checkout', async (req, res) => {\n  const order = { id: 1 };\n"
                                 "  await sendInvoiceEmail(order);\n  res.json(order);\n});\n\nmodule.exports = router;\n",
    "src/utils/mailer.js": "const nodemailer = require('nodemailer');\n\n"
                           "async function sendInvoiceEmail(order) {\n  // attach the GST invoice PDF\n"
                           "  return nodemailer.createTransport({}).sendMail({ subject: 'Invoice ' + order.id });\n}\n\n"
                           "const formatGstin = (gstin) => gstin.toUpperCase();\n\n"
                           "module.exports = { sendInvoiceEmail, formatGstin };\n",
    "src/config/keys.js": "module.exports = { api_key: \"sk-live-abcdefghijklmnop1234\" };\n",
    "tests/mailer.test.js": "const { formatGstin } = require('../src/utils/mailer');\n"
                            "test('gstin', () => expect(formatGstin('ab')).toBe('AB'));\n",
    "send_test_emails.js": "// one-off script\nconsole.log('sending');\n",
    ".env": "SECRET=abc\n",
    "logo.png": "not really a png",
}


class Prepare(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sdlc-pack-")
        self.env = {**os.environ, "CLAUDE_PROJECT_DIR": self.dir}
        for p, text in FILES.items():
            os.makedirs(os.path.dirname(os.path.join(self.dir, p)), exist_ok=True)
            with open(os.path.join(self.dir, p), "w") as f:
                f.write(text)
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")
        self.sdlc("init")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True, text=True).stdout

    def sdlc(self, *args, check=True):
        r = subprocess.run([sys.executable, SDLC, *args], cwd=self.dir, env=self.env, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise AssertionError(f"sdlc {args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def write(self, p, text):
        with open(os.path.join(self.dir, p), "w") as f:
            f.write(text)

    def test_scan_proposes_loose_scripts_and_skips_secrets_and_binaries(self):
        out = self.sdlc("prepare", "scan", "--write-ignore").stdout
        self.assertIn("send_test_emails.js", out)
        ignore = open(os.path.join(self.dir, ".sdlc/pack/ignore")).read()
        self.assertIn("send_test_emails.js", ignore)
        self.sdlc("prepare", "index")
        db = pack.sqlite3.connect(os.path.join(self.dir, ".sdlc/pack/index/index.sqlite"))
        paths = {p for (p,) in db.execute("SELECT path FROM files")}
        self.assertIn("src/utils/mailer.js", paths)
        for p in (".env", "logo.png", "send_test_emails.js", "package-lock.json"):
            self.assertNotIn(p, paths)
        gi = open(os.path.join(self.dir, ".sdlc/pack/.gitignore")).read()
        self.assertIn("index/", gi)

    def test_chunks_follow_declarations_and_routes(self):
        spans = pack.chunk_file("x.js", FILES["src/utils/mailer.js"])
        names = [s[0] for s in spans]
        self.assertIn("sendInvoiceEmail", names)
        self.assertIn("formatGstin", names)
        s = next(s for s in spans if s[0] == "sendInvoiceEmail")
        self.assertEqual((s[2], s[3]), (3, 6))
        routes = [s[0] for s in pack.chunk_file("r.js", FILES["src/routes/orderRoutes.js"])]
        self.assertIn("POST /checkout", routes)
        cls = pack.chunk_file("s.js", "const x = 1;\nclass Ship {\n  constructor() {\n    this.t = null;\n  }\n\n"
                                       "  async createOrder(o) {\n    if (o) {\n      return 1;\n    }\n  }\n}\n")
        self.assertEqual([(n, s, e) for n, _, s, e in cls],
                         [("(top of file)", 1, 1), ("Ship", 2, 2), ("Ship.constructor", 3, 5), ("Ship.createOrder", 7, 12)])
        py = pack.chunk_file("m.py", "import os\n\ndef a():\n    return 1\n\nclass B:\n    pass\n")
        self.assertEqual([(n, s, e) for n, _, s, e in py], [("(top of file)", 1, 2), ("a", 3, 4), ("B", 6, 7)])

    def test_hybrid_search_finds_by_name_and_by_meaning(self):
        self.sdlc("prepare", "index")
        out = self.sdlc("prepare", "search", "sendInvoiceEmail").stdout
        self.assertTrue(out.splitlines()[0].strip().startswith("1. src/utils/mailer.js"), out)
        self.assertIn("s", out.splitlines()[0].split("[")[1])
        res = json.loads(self.sdlc("prepare", "search", "where is the invoice email sent", "--json").stdout
                         .split("\n 1.")[0])
        self.assertEqual(res[0]["path"], "src/utils/mailer.js")
        self.assertIn("src/routes/orderRoutes.js", res[0]["used_by"])

    def test_card_skeleton_then_stale_then_refresh_keeps_descriptions(self):
        self.sdlc("prepare", "index")
        self.sdlc("prepare", "card", "src/utils/mailer.js", "--write")
        p = os.path.join(self.dir, ".sdlc/pack/files/src/utils/mailer.js.md")
        card = open(p).read()
        self.assertIn("- `sendInvoiceEmail` (L3-6): TODO", card)
        self.assertIn("- src/routes/orderRoutes.js", card)
        self.assertIn("## Tests\n- tests/mailer.test.js", card)
        self.assertRegex(card, r"risk: (low|medium|high)")
        filled = card.replace("(L3-6): TODO", "(L3-6): Sends the invoice email with the GST PDF.") \
                     .replace("Purpose: TODO: one or two lines: what this file is for and where its logic sits.",
                              "Purpose: All outgoing email.")
        filled = filled.replace("TODO", "done")
        self.write(".sdlc/pack/files/src/utils/mailer.js.md", filled)
        self.assertIn("1 ok", self.sdlc("prepare", "cards").stdout)
        self.write("src/utils/mailer.js", "// header\n" + FILES["src/utils/mailer.js"])
        self.sdlc("prepare", "update")
        self.assertIn("stale    src/utils/mailer.js", self.sdlc("prepare", "cards", "--stale").stdout)
        self.sdlc("prepare", "card", "src/utils/mailer.js", "--write")
        card = open(p).read()
        self.assertIn("- `sendInvoiceEmail` (L4-7): Sends the invoice email with the GST PDF.", card)
        self.assertIn("Purpose: All outgoing email.", card)

    def test_card_risk_comes_from_config(self):
        cp = os.path.join(self.dir, ".sdlc/config.json")
        cfg = json.load(open(cp))
        cfg.setdefault("autopilot", {})["risk_high"] = ["src/utils/mailer.js"]
        json.dump(cfg, open(cp, "w"))
        self.sdlc("prepare", "index")
        self.assertIn("risk: high", self.sdlc("prepare", "card", "src/utils/mailer.js").stdout)

    def test_context_fits_budget_and_quick_mode_caps_files(self):
        self.sdlc("prepare", "index")
        out = self.sdlc("prepare", "context", "add GSTIN to the invoice email", "--budget", "600").stdout
        self.assertIn("src/utils/mailer.js", out)
        used = int(out.split("(about ")[1].split(" ")[0])
        self.assertLessEqual(used, 600)
        r = self.sdlc("prepare", "context", "x", "--files", "a.js", "b.js", "c.js", "d.js", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("at most 3 files", r.stderr)
        out = self.sdlc("prepare", "context", "fix gstin", "--files", "src/utils/mailer.js").stdout
        self.assertIn("formatGstin", out)

    def test_secrets_are_redacted_in_context(self):
        self.sdlc("prepare", "index")
        out = self.sdlc("prepare", "context", "keys", "--files", "src/config/keys.js").stdout
        self.assertNotIn("sk-live-abcdefghijklmnop1234", out)
        self.assertIn("[REDACTED]", out)

    def test_selftest_and_status_gate(self):
        self.sdlc("prepare", "index")
        os.makedirs(os.path.join(self.dir, ".sdlc/pack"), exist_ok=True)
        self.write(".sdlc/pack/selftest.md", "- where is the invoice email sent? -> src/utils/mailer.js\n"
                                             "- checkout route -> src/routes/orderRoutes.js\n")
        out = self.sdlc("prepare", "selftest").stdout
        self.assertIn("2/2", out)
        r = self.sdlc("prepare", "status", "--check", "cards", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Not ready: cards", r.stderr)
        self.assertEqual(self.sdlc("prepare", "status", "--check", "index").returncode, 0)

    def test_prepare_workflow_is_on_the_menu_and_may_edit_pack_files(self):
        out = self.sdlc("workflow", "list").stdout
        self.assertIn("prepare", out)
        import workflow as wf
        import importlib
        os.environ["CLAUDE_PROJECT_DIR"] = self.dir
        k = importlib.import_module("sdlc")
        step = wf.load_defs()["prepare"]["steps"][2]
        self.assertIsNone(wf.path_allowed(k, {}, step, ".sdlc/pack/files/src/a.js.md"))
        self.assertIsNone(wf.path_allowed(k, {}, step, "backend/.sdlc/pack/files/src/a.js.md"))
        self.assertEqual(wf.path_allowed(k, {}, step, "src/a.js"), "not allowed")


if __name__ == "__main__":
    unittest.main()
