"""Only synthetic exports are read. The local fallback has an isolated HOME."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class PrepareTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / "work"
        self.analysis = self.work / "analysis"
        self.scripts = SCRIPTS
        self.source = ("--source", "demo=private.jsonl")
        self.raw = self.root / "private.jsonl"
        self.raw.write_text(json.dumps(dict(session_id="one", role="user", project="item",
                                             text="private-question",
                                             timestamp="2025-04-01T05:06:07Z")) + "\n")

    def command(self, *args, code=0):
        env = dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root))
        for k in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "OPENCLAW_STATE_DIR", "XDG_CONFIG_HOME",
                  "XDG_DATA_HOME", "APPDATA"):
            env.pop(k, None)
        cmd = [sys.executable, "-B", self.scripts / "prepare.py", "--work", "work",
               "--year", "2025", "--tz=+08:00", *args]
        result = subprocess.run(cmd, cwd=self.root, capture_output=True, env=env)
        self.assertEqual(result.returncode, code, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"private", result.stdout + result.stderr)
        if not code:
            return json.loads(result.stdout)

    def test_local_reuse_disabled_and_changed(self):
        initial = self.command(*self.source)
        self.assertFalse(initial["analysis_reused"])
        again = self.command(*self.source)
        self.assertTrue(again["analysis_reused"])
        self.assertEqual(again["cache"]["hits"], 1)
        self.assertTrue((self.work / "local/origins.jsonl").is_file())
        if os.name == "posix":
            for f in self.work.rglob("*"):
                self.assertEqual(f.stat().st_mode & 0o077, 0)
        self.raw.write_text(self.raw.read_text().replace("question", "answer"))
        self.assertFalse(self.command(*self.source)["analysis_reused"])
        self.assertIn("answer", (self.work / "local/events.jsonl").read_text())
        forced = self.command(*self.source, "--no-cache")
        self.assertFalse(forced["cache"]["enabled"] or forced["analysis_reused"])
        self.assertFalse(self.command(*self.source)["analysis_reused"])
        self.raw.write_text("")
        self.command(*self.source, code=2)

    def test_exports_only_order_aliases_and_scope(self):
        for name, runtime in (("a", "cc"), ("b", "codex")):
            row = dict(ts="2025-01-01T12:00:00Z", session=name, project=name,
                       device=name, runtime=runtime, text="private-question")
            (self.root / name).write_text(json.dumps(row) + "\n")
        aliases = self.root / "aliases.json"
        aliases.write_text("{}")
        inputs = ("--aliases", "aliases.json", "--inputs", "a", "b")
        self.assertEqual(self.command(*inputs)["devices"], 2)
        self.assertTrue(self.command(*inputs)["analysis_reused"])
        self.assertFalse(self.command(*inputs[:-2], "b", "a")["analysis_reused"])
        self.assertFalse(self.command(*inputs)["analysis_reused"])
        aliases.write_text('{"b":"a"}')
        self.assertFalse(self.command(*inputs)["analysis_reused"])
        self.assertEqual(len(json.loads((self.analysis / "projects.json").read_text())["projects"]), 1)
        self.assertFalse(self.command(*inputs, "--tz=-05:00")["analysis_reused"])
        self.command(*inputs, "--year", "2024", code=2)
        self.command(*inputs, *self.source, code=2)
        self.command(*inputs, "missing", code=2)
        self.command(*inputs, "./a", code=2)
        self.assertFalse((self.work / "cache").exists())
        self.assertFalse((self.work / "local").exists())

    def test_partial_and_damaged_analysis(self):
        self.command(*self.source)
        args = ("--inputs", "work/local/events.jsonl")
        for name in ("stats.json", "brief.json", "projects.json", "leads.md", "sessions.jsonl"):
            (self.analysis / name).write_text("{}")
            self.assertFalse(self.command(*args)["analysis_reused"])
        (self.analysis / "brief.json").unlink()
        self.assertFalse(self.command(*args)["analysis_reused"])
        partial = self.root / "partial"
        partial.write_bytes((self.work / "local/events.jsonl").read_bytes() + b"broken\n")
        for _ in range(2):
            r = self.command("--inputs", "partial")
            self.assertTrue(r["partial"])
            self.assertFalse(r["analysis_reused"])

    def test_script_change(self):
        self.scripts = self.root / "scripts"
        self.scripts.mkdir()
        for f in SCRIPTS.glob("*.py"):
            shutil.copy(f, self.scripts)
        self.command(*self.source)
        for name in ("analyze.py", "brief.py"):
            with (self.scripts / name).open("a") as f:
                f.write("\n# revised\n")
            self.assertFalse(self.command(*self.source)["analysis_reused"])

    def test_unowned_outputs_and_link(self):
        self.analysis.mkdir(parents=True)
        victim = self.analysis / "stats.json"
        victim.write_text("preserve")
        self.command(*self.source, code=2)
        self.assertEqual(victim.read_text(), "preserve")
        victim.unlink()
        self.command(*self.source)
        victim.unlink()
        try:
            victim.symlink_to(self.raw)
        except OSError:
            self.skipTest("Symlinks unavailable")
        self.command(*self.source, code=2)
        self.assertIn("private-question", self.raw.read_text())

    def test_source_must_not_scan_generated_files(self):
        self.command("--source", "demo=.", code=2)
        self.command(*self.source)
        self.command("--source", "demo=work/local", code=2)
        self.command("--source", "demo=work/analysis/stats.json", code=2)
        self.assertTrue(self.command(*self.source)["analysis_reused"])

    def test_demo_on_a_code_page_without_chinese(self):
        """Agents read a pipe. On most Windows systems it cannot carry the Chinese summaries."""
        samples = SCRIPTS.parent / "examples"
        for script, *args in (
                ("prepare.py", "--year", "2025", "--tz=+08:00", "--source", f"demo={samples / 'messages.jsonl'}",
                 "--device", "unknown", "--work", "work"),
                ("brief.py", "--analysis", "work/analysis", "--out", "work/excerpts.jsonl", "work/local/events.jsonl"),
                ("audit.py", "--analysis", "work/analysis", "--plan", samples / "plan.json",
                 "--story", samples / "story.json", "--out", "work/review.md"),
                ("render.py", "--stats", "work/analysis/stats.json", "--story", samples / "story.json", "--out", "report.html"),
                ("persona_draft.py", "--help"), ("find_work.py", "--help")):
            result = subprocess.run([sys.executable, "-B", SCRIPTS / script, *args], cwd=self.root,
                                    capture_output=True, env=dict(os.environ, PYTHONIOENCODING="cp1252"))
            self.assertEqual(result.returncode, 0, (script, result.stderr))


if __name__ == "__main__":
    unittest.main()
