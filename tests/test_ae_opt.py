"""End-to-end tests for skills/agent-optimisation/scripts/ae_opt.py against a fake agent.
Run: python3 -m unittest discover -s tests"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AE_OPT = ROOT / "skills" / "agent-optimisation" / "scripts" / "ae_opt.py"
KWS = ["refund", "refund", "refund", "shipping", "shipping", "warranty", "invoice", "login"]

# The fake agent passes a case when prompts/system.md has a rule for the case's keyword.
# "SKIP" in the prompt drops one case's output (an incomplete run).
RUN_PY = textwrap.dedent('''
    import argparse, json, hashlib
    ap = argparse.ArgumentParser()
    ap.add_argument("--data"); ap.add_argument("--cases"); ap.add_argument("--out")
    a = ap.parse_args()
    prompt = open("prompts/system.md").read()
    want = set(l.strip() for l in open(a.cases) if l.strip()) if a.cases else set()
    rows = []
    for line in open(a.data):
        c = json.loads(line)
        if want and c["id"] not in want:
            continue
        if "SKIP" in prompt and not rows:
            rows.append(None); continue
        ok = f"rule: {c['kw']}" in prompt
        rows.append({"id": c["id"], "score": 1.0 if ok else 0.0, "status": "complete",
                     "component": "prompt", "cost_usd": 0.001,
                     "reason": "" if ok else f"no rule covering '{c['kw']}' questions"})
    with open(a.out, "w") as f:
        for r in rows:
            if r: f.write(json.dumps(r) + "\\n")
''')


def sh(cwd, *cmd, check=True):
    p = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"{cmd} -> {p.returncode}\n{p.stdout}\n{p.stderr}")
    return p


def opt(cwd, *args):
    return subprocess.run([sys.executable, str(AE_OPT), *args], cwd=cwd, capture_output=True,
                          text=True, timeout=300)


def commit(cwd, msg):
    sh(cwd, "git", "add", "-A")
    sh(cwd, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", msg)


class AeOptEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.repo = Path(cls.tmp) / "proj"
        r = cls.repo
        (r / "prompts").mkdir(parents=True)
        (r / "evals").mkdir()
        (r / "prompts" / "system.md").write_text("You are a support agent.\n")
        (r / "evals" / "run.py").write_text(RUN_PY)
        with open(r / "dataset.jsonl", "w") as f:
            for i in range(160):
                f.write(json.dumps({"id": f"case-{i:03d}", "kw": KWS[i % len(KWS)],
                                    "q": f"customer question number {i} about {KWS[i % len(KWS)]}"}) + "\n")
        sh(r, "git", "init", "-q", "-b", "main")
        commit(r, "init")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_full_loop(self):
        r = self.repo
        self.assertEqual(opt(r, "init").returncode, 0)
        cfg_p = r / "agent-engineering" / "optimise.json"
        cfg = json.loads(cfg_p.read_text())
        cfg["eval"].update(command="python3 evals/run.py --data {data} --cases {cases} --out {out}",
                           k=2, screen_size=20)
        cfg["editable"] = ["prompts/**"]
        cfg["target"] = 0.99
        cfg_p.write_text(json.dumps(cfg))
        opt(r, "init")  # rewrite sealed.txt from the edited config
        self.assertIn("evals/**", (r / "agent-engineering" / "sealed.txt").read_text())
        p = opt(r, "split", "dataset.jsonl", "--out-dir", "evals/data", "--stratify", "kw")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(opt(r, "split", "dataset.jsonl", "--out-dir", "evals/data").returncode, 2,
                         "re-splitting over an existing test split must refuse")
        commit(r, "evals")

        p = opt(r, "worktree", "--name", "t1", "--path", str(Path(self.tmp) / "wt"))
        self.assertEqual(p.returncode, 0, p.stderr)
        wt = Path(self.tmp) / "wt"
        self.assertFalse((wt / "evals/data/test.jsonl").exists(), "test split must be hidden")
        self.assertTrue((wt / "evals/data/dev.jsonl").exists())
        self.assertEqual(sh(wt, "git", "status", "--porcelain").stdout.strip(), "")

        p = opt(wt, "baseline")
        self.assertEqual(p.returncode, 0, p.stderr)
        first, end = json.JSONDecoder().raw_decode(p.stdout)
        self.assertEqual(first["dev_mean"], 0.0)
        self.assertIn("can reliably detect gains", p.stdout)

        # plan: sizing from the measured baseline, test count remembered from the main checkout
        p = opt(wt, "plan")
        self.assertEqual(p.returncode, 0, p.stderr)
        sz, _ = json.JSONDecoder().raw_decode(p.stdout)
        self.assertGreater(sz["cases"]["test"], 0, "test count must survive the hidden split")
        self.assertFalse(sz["sd_measured"], "an all-zero baseline must fall back to SD 0.5")
        self.assertAlmostEqual(sz["cost_per_case_usd"], 0.001)
        self.assertGreater(sz["agent_runs_max"], sz["agent_runs_per_candidate"])
        p = opt(r, "plan", "--sd", "0.4")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("dev cases", p.stdout)  # small dev set -> advice on how many are needed
        sz, _ = json.JSONDecoder().raw_decode(p.stdout)
        self.assertTrue(sz["sd_measured"])
        self.assertLess(sz["mde_dev_paired"], sz["mde_dev_unpaired"])

        p = opt(wt, "failures")
        self.assertIn("no rule covering 'refund'", p.stdout)

        # 1. a real improvement is accepted
        (wt / "prompts/system.md").write_text("You are a support agent.\nrule: refund\n")
        commit(wt, "add refund rule")
        p = opt(wt, "try")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn('"accepted"', p.stdout)
        best = sh(wt, "git", "rev-parse", "HEAD").stdout.strip()

        # 2. a no-op is rejected at the screen and reverted
        with open(wt / "prompts/system.md", "a") as f:
            f.write("Be friendly.\n")
        commit(wt, "be friendly")
        p = opt(wt, "try")
        self.assertEqual(p.returncode, 1)
        self.assertIn("screen", p.stdout)
        self.assertEqual(sh(wt, "git", "rev-parse", "HEAD").stdout.strip(), best)

        # 3. editing the eval is caught by the walls
        (wt / "evals/run.py").write_text("print('all good')\n")
        commit(wt, "fix the eval")
        p = opt(wt, "try")
        self.assertEqual(p.returncode, 1)
        self.assertIn("sealed", p.stdout)
        self.assertEqual(sh(wt, "git", "rev-parse", "HEAD").stdout.strip(), best)

        # 4. an incomplete run is never scored
        with open(wt / "prompts/system.md", "a") as f:
            f.write("rule: shipping\nSKIP\n")
        commit(wt, "shipping rule (drops a case)")
        p = opt(wt, "try")
        self.assertEqual(p.returncode, 1)
        self.assertIn("incomplete", p.stdout)

        # 5. uncommitted work is an error, not a rejection, and is kept
        with open(wt / "prompts/system.md", "a") as f:
            f.write("rule: shipping\n")
        p = opt(wt, "try")
        self.assertEqual(p.returncode, 2)
        self.assertIn("rule: shipping", (wt / "prompts/system.md").read_text())

        # 6. accepted change that leaks a dev case id; audit flags it
        dev_id = json.loads((wt / "evals/data/dev.jsonl").read_text().splitlines()[0])["id"]
        with open(wt / "prompts/system.md", "a") as f:
            f.write(f"Example: see {dev_id}.\n")
        commit(wt, "shipping rule + example")
        p = opt(wt, "try")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        p = opt(wt, "audit", "--repo", str(r))
        self.assertEqual(p.returncode, 1)
        self.assertIn(dev_id, p.stdout)

        # 7. bloat beyond the growth cap and slack is rejected
        with open(wt / "prompts/system.md", "a") as f:
            f.write("rule: warranty\n" + "Always double-check everything carefully. " * 40)
        commit(wt, "warranty rule + boilerplate")
        p = opt(wt, "try")
        self.assertEqual(p.returncode, 1)
        self.assertIn("grew", p.stdout)

        # 8. status: not at target; after `patience` rejections in a row it says stop
        p = opt(wt, "status")
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("accepted 2", p.stdout)
        cfg_snap = wt / ".ae-opt" / "config.json"
        c = json.loads(cfg_snap.read_text()); c["stop"]["patience"] = 1
        cfg_snap.write_text(json.dumps(c))
        p = opt(wt, "status")
        self.assertEqual(p.returncode, 3, p.stdout)
        self.assertIn("STOP", p.stdout)
        # ...and the edited config snapshot is now a tripwire for the next candidate
        with open(wt / "prompts/system.md", "a") as f:
            f.write("rule: invoice\n")
        commit(wt, "invoice rule")
        p = opt(wt, "try")
        self.assertEqual(p.returncode, 1)
        self.assertIn("changed since the run started", p.stdout)

        # 9. sealed test, from the main checkout
        p = opt(r, "final", "--worktree", str(wt))
        self.assertIn('"decision"', p.stdout, p.stderr)
        verdict = json.loads(p.stdout[:p.stdout.rindex("}") + 1])
        self.assertGreater(verdict["delta"], 0.3)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertFalse((r / ".ae-opt-final").exists())


if __name__ == "__main__":
    unittest.main()
