"""Sampling must never change the denominator or release a private selection."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from brief import excerpts


class BriefTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name).resolve()
        self.files = [self.root / name / "events.jsonl" for name in ("red", "blue")]
        self.analysis = self.root / "analysis"
        def event(n, stamp, text):
            return dict(session="private-" + str(n), project="hidden", device="A",
                        ts=stamp, text=text, runtime="Codex")
        rows = [
            event(1, "2025-01-01T12:00:00Z", "第一次不会调光"),
            event(2, "2025-01-02T12:00:00Z", "private@example.org"),
            event(1, "2025-03-01T12:00:00Z", "已在现场用上了"),
        ]
        for file, data in zip(self.files, (rows, [dict(rows[0], device="B"),
                                                dict(rows[0], device="B", runtime="cc")])):
            file.parent.mkdir()
            file.write_text("".join(json.dumps(r)+"\n" for r in data), encoding="utf-8")
            origins = [dict(path="/invented/session.jsonl", line=i*10+2) for i in range(len(data))]
            file.with_name("origins.jsonl").write_text("".join(json.dumps(r)+"\n" for r in origins), encoding="utf-8")
        self.cli("analyze", "--year", "2025", "--tz", "UTC", "--brief", "--out", self.analysis, *self.files)

    def cli(self, name, *args, fail=False):
        r = subprocess.run([sys.executable, "-B", SCRIPTS / (name+".py"), *args],
                           cwd=self.root, capture_output=True)
        self.assertEqual(bool(r.returncode), fail, r.stderr.decode())
        self.assertNotIn(b"private@", r.stdout + r.stderr)
        return r

    def test_order_and_duplicate_exclusion(self):
        rows, count = excerpts(self.analysis, self.files, ["S0001", "F1:L3"], origins=True)
        self.assertEqual(count, 2)
        self.assertEqual([r["ref"] for r in rows], ["F1:L1", "F1:L3"])
        self.assertEqual([r["origin"]["line"] for r in rows], [2, 22])
        self.assertEqual(json.loads((self.analysis/"stats.json").read_bytes())["messages"], 4)
        for picks in (["F2:L1"], ["S9999"]):
            with self.assertRaises(ValueError):
                excerpts(self.analysis, self.files, picks)
        with self.assertRaises(ValueError):
            excerpts(self.analysis, self.files[::-1])
        self.files[1].write_bytes(b"")
        with self.assertRaises(ValueError):
            excerpts(self.analysis, self.files)

    def test_small_private_selection_only(self):
        full = (self.analysis/"brief.json").read_text(encoding="utf-8")
        self.assertNotIn("private", full)
        self.assertNotIn("hidden", full)
        self.assertNotIn("第一次不会调光", full)
        rows, count = excerpts(self.analysis, self.files, limit=1, chars=3)
        self.assertLessEqual(len(rows), 1)
        self.assertGreater(count, 1)
        self.assertNotIn("origin", rows[0])
        self.assertEqual(rows[0]["folder"], "hidden")
        out = self.root/"sample.jsonl"
        args = ["--analysis", self.analysis, "--out", out, "--pick", "F1:L2", *self.files]
        self.cli("brief", *args)
        self.assertNotIn("private", out.read_text(encoding="utf-8"))
        if os.name == "posix":
            self.assertFalse(out.stat().st_mode & 0o077)
        self.cli("brief", *args, fail=True)

    def test_one_draft_audit_and_render(self):
        book = dict(title="先亮一盏灯", subtitle="调光", scope="仅虚构演示", closing="亮了", takeaway="现场反馈",
                    chapters=[dict(title="开关", body="第一次调光", evidence=[dict(date="2025-01-01",fact="试用")])],
                    cases=[dict(projects=["P01"], chapters=[1], goal="private-goal", outcome="已用", why="重点", limit="不足")])
        draft = self.root/"draft.json"
        draft.write_text(json.dumps(book), encoding="utf-8")
        target, review = self.root/"demo.html", self.root/"review.md"
        args = ["--stats", self.analysis/"stats.json", "--story", draft, "--out", target, "--review", review]
        for extra in ([], ["--check"]):
            result = self.cli("render", *args, *extra, fail=True)
            self.assertIn(b"--first-work", result.stderr)
            self.assertFalse(target.exists())
            self.assertFalse(review.exists())
        args.extend(["--no-first-work", "nonvisual"])
        self.cli("render", *args, "--check")
        self.cli("render", *args)
        self.assertIn("仅一天", review.read_text(encoding="utf-8"))
        self.assertNotIn("private-goal", target.read_text(encoding="utf-8"))
        self.assertNotIn("private-goal", review.read_text(encoding="utf-8"))
        review.unlink()
        target.unlink()
        book["cases"][0]["chapters"] = []
        draft.write_text(json.dumps(book), encoding="utf-8")
        self.cli("render", *args, fail=True)
        self.assertFalse(target.exists())
