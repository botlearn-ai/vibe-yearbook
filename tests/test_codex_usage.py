"""Codex rollouts with forks, delegated threads and repeated counters. Synthetic rows only."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect
import usage

START = datetime(2025, 3, 1, 3, tzinfo=timezone.utc)


def at(seconds):
    return (START + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def uid(seconds, n=0):
    """A version 7 id. It starts with its creation time, which tells inherited turns from new ones."""
    ms = f"{int((START + timedelta(seconds=seconds)).timestamp() * 1000):012x}"
    return f"{ms[:8]}-{ms[8:]}-7{n:03x}-8000-{n:012x}"


def meta(seconds, sid, **fields):
    return dict(timestamp=at(seconds), type="session_meta", payload=dict(dict(id=sid, cwd="/w/shop"), **fields))


def turn(seconds, ident):
    return dict(timestamp=at(seconds), type="turn_context", payload=dict(turn_id=ident, model="gpt-5.4"))


def event(seconds, kind, **fields):
    return dict(timestamp=at(seconds), type="event_msg", payload=dict(fields, type=kind))


def said(seconds, text):
    return dict(timestamp=at(seconds), type="response_item", payload=dict(
        type="message", role="user", content=[dict(type="input_text", text=text)]))


def counters(n):
    return dict(input_tokens=n - 1, cached_input_tokens=n // 2, output_tokens=1, total_tokens=n)


def count(seconds, total, last=None):
    info = dict(total_token_usage=counters(total))
    if last:
        info["last_token_usage"] = counters(last)
    return event(seconds, "token_count", info=info)


def record(seconds, sid, ident, n, turn_id=None):
    return dict(timestamp=at(seconds), type="token_usage_record", payload=dict(
        thread_id=sid, turn_id=turn_id, response_id=ident, model="gpt-5.4", usage=counters(n)))


class CodexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def write(self, name, *rows):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def gather(self, *names):
        args = argparse.Namespace(year=2025, tz="UTC", source=True, device="A", jobs=1)
        calls = []
        events, coverage = collect.gather(args, timezone.utc, [("codex", self.root/n) for n in names or ["."]], None, calls)
        return [e["text"] for e in events], usage.aggregate(calls, 2025, timezone.utc), coverage

    def total(self, *rows):
        meter = usage.Meter("Codex", collect.stamp, 2025, timezone.utc, datetime(2026, 1, 1, tzinfo=timezone.utc))
        for row in rows:
            meter.observe(row, "s")
        return sum(row[3] for _, row in meter.calls)

    def test_fork_counts_only_its_own_turns(self):
        parent, first, second = uid(0), uid(1, 1), uid(60, 2)
        shared = [turn(1, first), said(1, "数一下喂猫次数"), count(5, 100, 100), count(9, 150, 50)]
        self.write("sessions/parent.jsonl", meta(0, parent), *shared, turn(60, second), said(60, "再加个按钮"), count(65, 190, 40))
        child, own = uid(300, 3), uid(301, 4)
        # The replayed rows carry the time of the fork, not their own.
        copied = [dict(row, timestamp=at(300)) for row in shared]
        for name, fields in (("user", dict(forked_from_id=parent)), ("agent", dict(source=dict(subagent=dict(
                thread_spawn=dict(parent_thread_id=parent)))))):
            with self.subTest(name):
                self.write("sessions/child.jsonl", meta(300, child, **fields), meta(300, parent), *copied,
                           event(301, "task_started", turn_id=own), turn(301, own), said(301, "换个颜色"),
                           count(305, 150), count(309, 175, 25))
                texts, tokens, _ = self.gather()
                self.assertEqual(tokens["total"], 190 + 25)
                self.assertEqual(texts, ["数一下喂猫次数", "再加个按钮"] + ["换个颜色"] * (name == "user"))
                self.assertEqual(tokens.get("subagentTokens"), None if name == "user" else 25)

    def test_database_copy_of_a_fork(self):
        parent, child = uid(0), uid(300, 3)
        with closing(sqlite3.connect(self.root/"thread_history_1.sqlite")) as db:
            db.execute("CREATE TABLE thread_items(thread_id,turn_id,created_at_ms,item_json,item_type)")
            for sid, ident, seconds, text in ((parent, uid(1, 1), 1, "旧问题"), (child, uid(1, 1), 1, "旧问题"),
                                              (child, uid(301, 4), 301, "新问题"), (child, "legacy", 302, "没有时间的编号")):
                item = dict(type="userMessage", content=[dict(type="text", text=text)])
                db.execute("INSERT INTO thread_items VALUES (?,?,?,?,'userMessage')",
                           (sid, ident, int((START.timestamp() + seconds) * 1000), json.dumps(item)))
            db.commit()
        texts, _, coverage = self.gather("thread_history_1.sqlite")
        self.assertEqual(texts, ["旧问题", "新问题", "没有时间的编号"])
        self.assertEqual(coverage["sources"][0]["excluded"]["inherited_by_fork"], 1)

    def test_two_reports_of_one_response(self):
        sid, ident = uid(0), uid(1, 1)
        head = [meta(0, sid), turn(1, ident)]
        a, b = record(5, sid, "a", 30, ident), count(5, 30, 30)
        self.assertEqual(self.total(*head, a, b), 30)
        self.assertEqual(self.total(*head, b, a), 30)
        self.assertEqual(self.total(*head, a, dict(b, timestamp=at(40))), 30)
        # The confirmation can come after the next response, or never.
        self.assertEqual(self.total(*head, a, record(6, sid, "b", 50, ident), count(7, 30, 30), count(8, 80, 50)), 80)
        self.assertEqual(self.total(*head, a), 30)
        self.assertEqual(self.total(*head, a, event(6, "task_complete", turn_id=ident)), 30)
        self.assertEqual(self.total(*head, a, record(6, sid, "a", 30, ident)), 30)
        # Two calls of equal size are still two calls.
        self.assertEqual(self.total(*head, a, b, record(8, sid, "b", 30, ident), count(8, 60, 30)), 60)
        # A repeated snapshot does not stand in for the next response.
        self.assertEqual(self.total(*head, b, b, a, record(8, sid, "b", 30, ident)), 60)
        # Threads that share a file through a parent report their own records only.
        self.assertEqual(self.total(*head, record(5, uid(9, 9), "x", 70), a, b), 30)

    def test_cumulative_counters(self):
        def rows(*totals):
            return [count(i, n) for i, n in enumerate(totals)]
        self.assertEqual(self.total(*rows(500, 530, 530, 520, 550)), 50)  # Late and repeated snapshots.
        self.assertEqual(self.total(*rows(500, 530, 3, 13)), 40)  # A real reset.
        self.assertEqual(self.total(*rows(500)), 0)  # May include an earlier year.
        self.assertEqual(self.total(count(0, 500, 20), count(1, 500, 20), count(2, 560, 60)), 80)
        self.assertEqual(self.total(event(0, "token_count", info=None), count(1, 40, 40)), 40)

    def test_parent_counters_repeated_after_the_first_turn(self):
        head = [meta(0, "child", forked_from_id="parent"), count(0, 300, 40), turn(1, None)]
        self.assertEqual(self.total(*head, count(1, 50, 50), count(1, 300, 40), count(2, 312, 12)), 12)

    def test_copies_of_a_rollout_and_damage(self):
        sid = uid(0)
        rows = [meta(0, sid), turn(1, uid(1, 1)), said(1, "你好"), count(5, 100, 100), count(9, 150, 50)]
        self.write("sessions/2025/03/01/rollout-a.jsonl", *rows)
        self.write("archived_sessions/rollout-a.jsonl", *rows)
        texts, tokens, _ = self.gather()
        self.assertEqual((texts, tokens["total"]), (["你好"], 150))
        path = self.root/"sessions/2025/03/01/rollout-a.jsonl"
        path.write_bytes(path.read_bytes() + b'{"timestamp":"2025-03-01T03:00:12Z","type":"event_msg","payl')
        coverage = self.gather()[2]
        self.assertEqual(coverage["sources"][0]["excluded"]["unfinished_line"], 1)
        self.assertEqual(coverage["usage"]["unreadFiles"], 0)  # The client is still writing.
        path.write_bytes(path.read_bytes() + b"\n")
        texts, tokens, coverage = self.gather()
        self.assertEqual((coverage["usage"]["unreadFiles"], tokens["unreadLogs"], tokens["total"]), (1, 1, 150))

    def test_unattended_sessions_count_without_being_quoted(self):
        for i, (source, scope) in enumerate(((dict(source="exec"), "automaticTokens"),
                                             (dict(source=dict(subagent="review")), "subagentTokens"),
                                             (dict(source="cli"), None))):
            with self.subTest(scope):
                sid = uid(i, i)
                self.write("sessions/a.jsonl", meta(0, sid, **source), turn(1, uid(5, 1)), said(6, "写个脚本"), count(7, 80, 80))
                texts, tokens, _ = self.gather()
                self.assertEqual((texts, tokens["total"]), ([] if scope else ["写个脚本"], 80))
                self.assertEqual({k: v for k, v in tokens.items() if k.endswith("Tokens") and k != "pricedTokens"},
                                 {scope: 80} if scope else {})

    def test_pictures_do_not_make_a_second_message(self):
        sid = uid(0)
        typed = "这里对不齐"
        picture = '<image name=[Image #1] path="/tmp/a.png">\n</image>\n'
        self.write("sessions/a.jsonl", meta(0, sid), turn(1, uid(1, 1)), said(1.5, picture + "[Image #1] " + typed))
        self.write("history.jsonl", dict(session_id=sid, ts=int(START.timestamp()) + 1, text="[Image #1] " + typed))
        self.assertEqual(self.gather()[0], [typed])


if __name__ == "__main__":
    unittest.main()
