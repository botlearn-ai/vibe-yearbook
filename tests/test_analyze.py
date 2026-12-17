"""Behavioral checks on synthetic histories. No real conversation data required."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import analyze


def event(stamp, project, runtime="cc", sid="private-session",
          device="private-laptop", text="private-message"):
    return dict(ts=stamp, project=project, runtime=runtime, session=sid,
                device=device, text=text)


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.out = self.root / "report"

    def write_rows(self, name, rows):
        with (self.root / name).open("w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row) + "\n")

    def cli(self, *args, code=0):
        cmd = [sys.executable, "-B", analyze.__file__, "--year", "2025",
               "--tz=+08:00", "--out", "report", *args]
        result = subprocess.run(cmd, cwd=self.root, capture_output=True)
        self.assertEqual(result.returncode, code, result.stderr.decode())
        return result.stdout + result.stderr

    def read(self, name):
        return (self.out / name).read_text(encoding="utf-8")

    def test_project_aliases_and_cross_device_dedup(self):
        first = event("2025-01-31T15:00:00Z", "private-main", text="private-message 测试")
        self.write_rows("a", [
            event("2025-02-02T00:00:00Z", "private-main", "Codex"),
            first,
            event("2025-01-31T16:00:00Z", "private-fork", text="private-message 发布"),
            event("2025-01-31T16:01:00Z", "private-side"),
            event("2025-12-31T23:00:00Z", "private-main"),
        ])
        self.write_rows("b", [
            dict(first, ts="2025-01-31T23:00:00+08:00", runtime="Claude Code",
                 device="private-desktop"),
            event("2025-02-01T17:00:00Z", "private-fork", "private-tool",
                  device="private-desktop"),
        ])
        self.cli("a", "b")
        before = self.read("stats.json")
        self.assertEqual(len(json.loads(self.read("projects.json"))["projects"]), 3)
        (self.root / "aliases").write_text(
            '{"private-main":"private-group","private-fork":"private-group"}', encoding="utf-8")
        out = self.cli("--aliases", "aliases", "a", "b")
        self.assertNotIn(b"private-", out)
        for path in self.out.iterdir():
            self.assertNotIn("private-", self.read(path.name))
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.assertEqual(self.read("stats.json"), before)
        self.assertEqual(json.loads(before)["messages"], 5)
        a, b = json.loads(self.read("projects.json"))["projects"]
        self.assertEqual((a["id"], b["id"]), ("P01", "P02"))
        self.assertEqual((a["firstRef"], a["lastRef"]), ("F1:L2", "F1:L1"))
        self.assertEqual((a["activeDays"], a["spanDays"], a["sessions"]), (3, 3, 3))
        self.assertEqual(a["monthly"]["02"]["runtimes"],
                         {"Claude Code": 1, "Other": 1, "Codex": 1})
        self.assertEqual(a["deviceRuntimes"]["D02"], {"Other": 1})
        sessions = [json.loads(row) for row in self.read("sessions.jsonl").splitlines()]
        self.assertEqual(len(sessions), 3)
        session = sessions[0]
        self.assertEqual(session["refs"], ["F1:L2", "F1:L3", "F1:L4"])
        self.assertEqual(session["projects"], ["P01", "P02"])
        self.assertEqual(session["cues"], ["执行与检查", "成果与复用"])
        self.assertEqual(session["first"], "2025-01-31T23:00:00+08:00")
        self.assertEqual(session["last"], "2025-02-01T00:01:00+08:00")

    def test_tied_projects_and_unassigned_traffic(self):
        self.write_rows("x", [
            event("2025-02-01T00:00:00Z", "old", runtime="Codex"),
            event("2025-02-02T00:00:00Z", "old"),
            event("2025-02-03T00:00:00Z", "new"),
            event("2025-02-03T00:01:00Z", "new"),
            event("2025-02-03T00:02:00Z", "", runtime="OpenClaw", device=""),
            event("2025-02-03T00:03:00Z", "unknown", runtime="WorkBuddy", device=""),
            event("2025-02-03T00:04:00Z", "-", device="unknown"),
            event("2025-04-01T00:00:00Z", "unknown", device=""),
        ])
        self.cli("x")
        matrix = json.loads(self.read("projects.json"))
        self.assertEqual(len(matrix["monthly"]), 12)
        self.assertEqual([p["id"] for p in matrix["projects"]], ["P01", "P02", "P00"])
        feb = matrix["monthly"]["02"]
        self.assertEqual(feb["topProjects"], ["P01", "P02"])
        self.assertEqual(feb["devices"]["D00"], 3)
        self.assertEqual(feb["unassigned"], 3)
        self.assertEqual(feb["withoutTop"]["P01"],
                         {"Claude Code": 3, "OpenClaw": 1, "WorkBuddy": 1, "Codex": 0})
        self.assertEqual(feb["withoutTop"]["P02"]["Codex"], 1)
        self.assertEqual(feb["withoutTop"]["P02"]["Claude Code"], 2)
        for month in ("03", "04"):
            self.assertEqual(matrix["monthly"][month]["topProjects"], [])
            self.assertEqual(matrix["monthly"][month]["withoutTop"], {})

    def test_broken_alias_map_fails_closed_and_does_not_echo_values(self):
        self.write_rows("x", [event("2025-01-03T00:00:00Z", "private-repo")])
        for body in ('{"private-repo":1}', "[]", "{", '{"private-repo":"unknown"}',
                     '{"private-repo":"b","b":"c"}', '{"private-repo":"a","private-repo":"b"}'):
            with self.subTest(body=body):
                (self.root / "aliases").write_text(body, encoding="utf-8")
                self.assertNotIn(b"private-", self.cli("--aliases", "aliases", "x", code=2))
                self.assertFalse(self.out.exists())

    def test_empty_index_and_output_collisions(self):
        self.write_rows("x", [event("2024-12-03T00:00:00Z", "gone")])
        self.cli("x", code=2)
        self.assertEqual(self.read("sessions.jsonl"), "")
        self.assertEqual(json.loads(self.read("projects.json"))["projects"], [])
        for name in ("projects.json", "sessions.jsonl"):
            (self.out / name).write_text("{}", encoding="utf-8")
            self.cli("--aliases", "report/" + name, "x", code=2)
            self.cli("report/" + name, code=2)
            self.assertEqual(self.read(name), "{}")


if __name__ == "__main__":
    unittest.main()
