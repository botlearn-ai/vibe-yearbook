"""Synthetic histories only. Exercise the CLI and the worker subprocess path."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "collect.py"
STAMP = "2025-02-01T08:00:00+08:00"


def msg(text, **fields):
    return dict(role="user", text=text, sessionId="s", timestamp=STAMP, **fields)


class CollectTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.cache = self.root / "local-cache"
        self.count = 0

    def write(self, name, *lines):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join((line if isinstance(line, str) else json.dumps(line)) + "\n"
                                for line in lines), encoding="utf-8")
        return path

    def collect(self, *sources, jobs=2, cache=True, tz="+08:00", reject=False):
        self.count += 1
        out = self.root / f"run{self.count}"
        cmd = [sys.executable, "-B", str(SCRIPT), "--year", "2025", "--device", "A",
               "--tz=" + tz, "--jobs", str(jobs), "--out", str(out)]
        if cache:
            cmd += ["--cache", str(self.cache)]
        for source in sources:
            cmd += ["--source", source]
        result = subprocess.run(cmd, cwd=self.root, capture_output=True, timeout=30)
        if reject:
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        coverage = json.loads((out / "coverage.json").read_bytes())
        events, origins = [[json.loads(line) for line in (out / f"{name}.jsonl").read_bytes().splitlines()]
                           for name in ("events", "origins")]
        self.assertEqual(len(events), len(origins))
        self.assertNotIn(str(self.root), json.dumps([events, coverage]))
        if os.name == "posix":
            for p in out.iterdir():
                self.assertFalse(p.stat().st_mode & 0o077)
        return events, origins, coverage

    def test_parallel_ties_order_dedup_and_workbuddy_lines(self):
        cc = self.write("a.jsonl", msg("same"), msg("same"))
        wb = self.write("projects/shop/b.ndjson", "", dict(role="assistant", text="ignored"),
                        dict(role="user", created_at_ms=1738368000000, sessionId="w",
                             content=[dict(type="text", text="same")]))
        last = self.write("c.jsonl", msg("last"))
        sources = ("cc=a.jsonl", "workbuddy=projects", "claude-code=c.jsonl")
        serial = self.collect(*sources, jobs=1, cache=False)
        parallel = self.collect(*sources)
        warm = self.collect(*sources)
        self.assertEqual(serial[:2], parallel[:2])
        self.assertEqual(parallel[:2], warm[:2])
        self.assertEqual([r["text"] for r in warm[0]], ["same", "same", "last"])
        self.assertEqual(warm[1], [dict(path=str(f), line=i) for f, i in ((cc, 1), (wb, 3), (last, 1))])
        self.assertEqual(warm[2]["cache"]["hits"], 3)
        self.assertEqual(warm[2]["cache"]["reads"], 0)
        if os.name == "posix":
            for p in [self.cache, *self.cache.rglob("*")]:
                self.assertFalse(p.stat().st_mode & 0o077)

    def test_changed_removed_and_invalid_files(self):
        path = self.write("data/1.jsonl", msg("old"))
        removed = self.write("data/2.jsonl", msg("remove"))
        self.write("data/3.jsonl", msg("keep"))
        self.collect("cc=data")
        self.write("data/1.jsonl", msg("replacement"))
        removed.unlink()
        events, _, stats = self.collect("cc=data")
        self.assertEqual({r["text"] for r in events}, {"keep", "replacement"})
        self.assertEqual(stats["cache"]["hits"], 1)
        self.assertEqual(stats["cache"]["reads"], 1)
        path.write_text("invalid\n", encoding="utf-8")
        for _ in range(2):
            events, _, stats = self.collect("cc=data")
            self.assertEqual([r["text"] for r in events], ["keep"])
            self.assertEqual(stats["sources"][0]["errors"]["invalid_json_line"], 1)
            self.assertEqual(stats["cache"]["reads"], 1)

    def test_timezone_boundary(self):
        self.write("x.jsonl", dict(msg("late"), timestamp="2024-12-31T18:00:00Z"))
        self.assertEqual(len(self.collect("cc=x.jsonl")[0]), 1)
        self.assertEqual(self.collect("cc=x.jsonl", tz="UTC")[0], [])

    def test_database_reapplies_automation_and_project_metadata(self):
        self.write("x.jsonl", msg("human"))
        sources = ("codex=x.jsonl", "cc=other.jsonl", "codex=db.sqlite")
        self.write("other.jsonl", msg("unrelated"))
        with closing(sqlite3.connect(self.root / "db.sqlite")) as db:
            db.executescript("""
                CREATE TABLE threads(id TEXT, cwd TEXT);
                INSERT INTO threads VALUES ('s', '/example/project');
                CREATE TABLE automation_runs(thread_id TEXT);
            """)
            original = self.collect(*sources)
            self.assertEqual(original[0][0]["project"], "project")
            db.execute("INSERT INTO automation_runs VALUES ('s')")
            db.commit()
            events, _, stats = self.collect(*sources)
            self.assertEqual([r["text"] for r in events], ["unrelated"])
            self.assertGreaterEqual(stats["cache"]["reads"], 1)
            db.execute("DELETE FROM automation_runs")
            db.commit()
            self.assertEqual(self.collect(*sources)[:2], original[:2])

    @unittest.skipUnless(os.name == "posix", "symlink permissions")
    def test_reject_linked_cache(self):
        self.write("x.jsonl", msg("private"))
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir(mode=0o700)
        self.cache.symlink_to(elsewhere, target_is_directory=True)
        self.collect("cc=x.jsonl", reject=True)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_cache_cannot_expand_authorized_scope(self):
        self.write("data/a.jsonl", msg("in scope"))
        self.write("data/b.jsonl", msg("outside new scope"))
        self.assertEqual(len(self.collect("cc=data")[0]), 2)
        only, origins, _ = self.collect("cc=data/a.jsonl")
        self.assertEqual([event["text"] for event in only], ["in scope"])
        self.assertEqual([Path(entry["path"]).name for entry in origins], ["a.jsonl"])

    def test_cross_file_session_block_is_replayed(self):
        self.write("x.jsonl", msg("personal"))
        self.write("meta.jsonl", dict(type="session_meta", payload=dict(id="s", source="cron")))
        self.assertEqual(self.collect("cc=x.jsonl", "cc=meta.jsonl")[0], [])
        self.assertEqual(self.collect("cc=x.jsonl", "cc=meta.jsonl")[0], [])
        self.assertEqual([e["text"] for e in self.collect("cc=x.jsonl")[0]], ["personal"])

    def test_corrupt_cache_and_future_input_are_refreshed(self):
        self.write("x.jsonl", msg("human"))
        args = ("cc=x.jsonl",)
        original = self.collect(*args)
        file, = self.cache.glob("*.cache")
        file.write_bytes(b"interrupted cache")
        repaired = self.collect(*args)
        self.assertEqual(original[:2], repaired[:2])
        self.assertEqual(repaired[2]["cache"]["reads"], 1)
        self.write("x.jsonl", msg("human"), dict(msg("future"), timestamp="9999-01-02T12:00:00Z"))
        for _ in range(2):
            events, _, stats = self.collect(*args)
            self.assertEqual([r["text"] for r in events], ["human"])
            self.assertEqual(stats["cache"]["reads"], 1)
            self.assertEqual(stats["sources"][0]["excluded"]["after_cutoff"], 1)

    def test_openclaw_control_messages_and_human_requests(self):
        keep = ["请解释 HEARTBEAT.md 的用途", "Read HEARTBEAT.md and improve the docs",
                "帮我设置每天凌晨三点写梦境日记", "请分析这段日志：\nRead HEARTBEAT.md if it exists",
                "[2025-02-01 03:00] 请帮我检查 cron", "我是你的角色提示词编辑助手"]
        samples = [(body, {}) for body in keep] + [
            ("[Sat 2025-02-01 03:00 GMT+8] Read HEARTBEAT.md if it exists", {}),
            ("2025-02-01T03:00:00Z HEARTBEAT_OK", {}),
            ("ping", {"metadata": {"is_heartbeat": True}}),
            ("[2025-02-01 03:00] [cron:abc] nightly task", {}),
            ("daily", {"meta": {"trigger": "scheduled"}}),
            ("restore", {"metadata": {"source": {"kind": "context_restore"}}}),
            ("<role_prompt>injected</role_prompt>", {})]
        messages = [dict(type="message", timestamp=STAMP,
                         message=dict(role="user", content=[dict(type="text", text=body)], **fields))
                    for body, fields in samples]
        self.write("history.jsonl", *messages)
        with closing(sqlite3.connect(self.root / "history.sqlite")) as db:
            db.execute("CREATE TABLE session_windows(session_id,session_key)")
            db.execute("INSERT INTO session_windows VALUES ('s','agent:main:main')")
            db.execute("CREATE TABLE transcript_events(session_id,event_json,created_at)")
            db.executemany("INSERT INTO transcript_events VALUES ('s',?,?)",
                           [(json.dumps(m), STAMP) for m in messages])
            db.commit()
        for filename in ("history.jsonl", "history.jsonl", "history.sqlite"):
            rows, _, stats = self.collect("openclaw=" + filename)
            self.assertEqual([r["text"] for r in rows], keep)
            self.assertEqual(stats["sources"][0]["excluded"],
                             {"heartbeat": 3, "scheduled": 2, "injected": 2})

    def test_repetition_warns_without_changing_activity(self):
        self.write("daily.jsonl", *(dict(msg("继续"), timestamp=f"2025-02-{day:02}T03:00:00+08:00")
                                   for day in (1, 2, 4, 5, 6, 7)),
                   dict(msg("[cron:job] daily"), timestamp="2025-02-03T03:00:00+08:00"))
        rows, _, stats = self.collect("openclaw=daily.jsonl")
        self.assertEqual(len(rows), 6)
        self.assertEqual(stats["review_repeated_messages"], {})
        self.write("regular.jsonl", *(dict(msg("继续"), timestamp=f"2025-02-{day:02}T03:00:00+08:00")
                                     for day in range(1, 6)))
        rows, _, stats = self.collect("openclaw=regular.jsonl")
        self.assertEqual(len(rows), 5)
        self.assertEqual(stats["review_repeated_messages"], {"regular": 5})
        self.assertNotIn("继续", json.dumps(stats, ensure_ascii=False))

    def test_openclaw_registry_blocks_previously_cached_session(self):
        self.write("sessions/s.jsonl", msg("human"))
        self.assertEqual(len(self.collect("openclaw=sessions")[0]), 1)
        registry = self.write("sessions/sessions.json", {"agent:main:cron:x": {"sessionId": "s"}})
        rows, _, coverage = self.collect("openclaw=sessions")
        self.assertEqual(rows, [])
        self.assertEqual(coverage["cache"]["reads"], 1)
        self.assertEqual(coverage["cache"]["hits"], 1)
        registry.unlink()
        self.assertEqual(len(self.collect("openclaw=sessions")[0]), 1)

    def test_legacy_opencode_references_message_file(self):
        source = self.write("export/message/job/msg_ok.json", msg("human"))
        self.write("export/part/msg_ok/one.json", dict(type="text", text="body"))
        events, origins, coverage = self.collect("opencode=export")
        self.assertEqual([r["text"] for r in events], ["body"])
        self.assertEqual(origins, [{"path": str(source), "line": None}])
        self.assertEqual(coverage["cache"]["hits"], 0)
