"""Sealed-guard and agent-optimisation hint tests. Run: python3 -m unittest discover -s tests"""
import tempfile
import unittest
import uuid
from pathlib import Path

from test_hooks import run, ae_hook


class SealedGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "agent-engineering").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, env=None, content="x = 1\n"):
        return run("pre-write", {"cwd": str(self.root), "tool_name": "Edit",
                                 "tool_input": {"file_path": path, "new_string": content}},
                   env=env)

    def seal(self, text):
        (self.root / "agent-engineering" / "sealed.txt").write_text(text)

    def denied(self, out):
        return bool(out) and out["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_no_sealed_file_means_no_guard(self):
        self.assertFalse(self.denied(self.write("evals/graders/judge.py")))

    def test_blocks_sealed_paths_relative_and_absolute(self):
        self.seal("# frozen during optimisation\nevals/graders/\nevals/data/test*.jsonl\n"
                  "./Makefile\n")
        for p in ("evals/graders/judge.py", str(self.root / "evals/data/test.jsonl"),
                  "evals/data/test_v2.jsonl", "Makefile",
                  "agent-engineering/sealed.txt"):
            with self.subTest(p=p):
                self.assertTrue(self.denied(self.write(p)))

    def test_allows_unsealed_paths(self):
        self.seal("evals/graders/\nevals/data/test.jsonl\n")
        for p in ("prompts/system.md", "evals/data/train.jsonl", "evals/graders_notes.md",
                  "/elsewhere/evals/graders/x.py"):
            with self.subTest(p=p):
                self.assertFalse(self.denied(self.write(p)))

    def test_can_be_disabled(self):
        self.seal("evals/graders/\n")
        self.assertFalse(self.denied(self.write("evals/graders/judge.py",
                                                env={"AE_SEALED_GUARD": "off"})))

    def test_codex_patch_paths_are_checked(self):
        self.seal("evals/graders/\n")
        patch = "*** Begin Patch\n*** Update File: evals/graders/judge.py\n@@\n-a\n+b\n*** End Patch"
        out = run("pre-write", {"cwd": str(self.root), "tool_input": {"command": patch}},
                  harness="codex")
        self.assertTrue(out)


class OptimisationHint(unittest.TestCase):
    def test_optimisation_wording_hints_the_skill(self):
        for prompt in ("Run GEPA on our extraction pipeline",
                       "Can we optimize my agent automatically?",
                       "Set up a DSPy program and compile it",
                       "Let claude improve the retrieval agent on a loop overnight",
                       "keep iterating until accuracy reaches 90%",
                       "build a self-improving agent", "auto-tune the RAG settings"):
            with self.subTest(prompt=prompt):
                self.assertIn("agent-optimisation", ae_hook.skills_for(prompt))

    def test_ordinary_wording_does_not(self):
        for prompt in ("Optimise the docker build", "the agent is stuck in a loop",
                       "make the SQL query faster", "Our bot invents order numbers",
                       "Switch to a cheaper model"):
            with self.subTest(prompt=prompt):
                self.assertNotIn("agent-optimisation", ae_hook.skills_for(prompt))

    def test_optimisation_outranks_accuracy(self):
        skills = ae_hook.skills_for("accuracy is low; optimise the agent automatically")
        self.assertEqual(skills[0], "agent-optimisation")


if __name__ == "__main__":
    unittest.main()


class AeOptCountsAsEval(unittest.TestCase):
    def test_ae_opt_eval_subcommands(self):
        for cmd in ("python3 ~/.claude/skills/agent-optimisation/scripts/ae_opt.py try",
                    "cd ../wt && python3 /x/ae_opt.py baseline --k 3",
                    "python3 ae_opt.py final --worktree ../wt"):
            with self.subTest(cmd=cmd):
                self.assertTrue(ae_hook.is_eval_command(cmd))
        for cmd in ("python3 ae_opt.py status", "python3 ae_opt.py audit", "cat ae_opt.py"):
            with self.subTest(cmd=cmd):
                self.assertFalse(ae_hook.is_eval_command(cmd))

    def test_session_start_flags_optimiser_worktree(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "requirements.txt").write_text("anthropic\n")
            (root / ".ae-opt").mkdir()
            (root / ".ae-opt" / "state.json").write_text("{}")
            out = run("session-start", {"cwd": str(root)})
            self.assertIn("ae_opt optimisation worktree",
                          out["hookSpecificOutput"]["additionalContext"])
