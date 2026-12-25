"""Stores of other assistants: several copies of a call, delegated sessions, weak identifiers. Synthetic data only."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect
import usage

TS = "2025-12-02T00:00:00Z"
SEC = 1764633600


def varint(n):
    out = b""
    while n > 127:
        out, n = out + bytes([n & 127 | 128]), n >> 7
    return out + bytes([n])


def pb(*fields):
    """Encode (number, value) pairs. Nested messages and strings are bytes."""
    return b"".join(varint(n << 3) + varint(v) if isinstance(v, int) else varint(n << 3 | 2) + varint(len(v)) + v
                    for n, v in fields)


def meter(rt, *rows, sid="s"):
    m = usage.Meter(rt, collect.stamp, 2025, timezone.utc, datetime(2026, 1, 1, tzinfo=timezone.utc))
    for row in rows:
        m.observe(row, sid)
    return [r for _, r in m.calls]


class StoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def write(self, name, *rows):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        return path

    def database(self, name, tables):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            for table, (columns, rows) in tables.items():
                db.execute(f"CREATE TABLE {table}({','.join(columns)})")
                db.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(columns))})", rows)
            db.commit()
        return path

    def gather(self, *sources):
        """Read native roots the way automatic discovery does."""
        args = argparse.Namespace(year=2025, tz="UTC", source=None, device="A", jobs=1)
        calls = []
        events, coverage = collect.gather(args, timezone.utc, [(n, self.root/p) for n, p in sources], None, calls)
        self.assertFalse([s["errors"] for s in coverage["sources"] if s["errors"]])
        return usage.aggregate(calls, 2025, timezone.utc), [e["text"] for e in events], calls

    def test_hermes_sums_each_session_once(self):
        fields = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
        costs = ("estimated_cost_usd", "actual_cost_usd")
        rows = [("a", SEC, "cli", "m1", 100, 10, 50, 0, 0.5, None), ("b", SEC, "cron", "m1", 7, 0, 0, 0, None, None),
                ("c", SEC, "cli", "m1", 0, 0, 0, 0, None, None), ("old", SEC - 4 * 10**7, "cli", "m1", 9, 0, 0, 0, None, None)]
        tables = dict(sessions=(("id", "started_at", "source", "model") + fields + costs, rows))
        self.database("state.db", tables)
        tokens, texts, calls = self.gather(("Hermes", "state.db"))
        self.assertEqual((tokens["total"], tokens["automaticTokens"], texts), (167, 7, []))
        self.assertEqual(calls[0][-1], {"loggedNano": 500000000})
        # Newer versions split a session by model. The two tables hold the same calls.
        tables["session_model_usage"] = (("session_id", "model") + fields, [("a", "gpt-5.4", 60, 10, 50, 0), ("a", "kimi-k3", 40, 0, 0, 0)])
        self.database("new/state.db", tables)
        tokens = self.gather(("Hermes", "new/state.db"))[0]
        self.assertEqual((tokens["total"], tokens["models"]), (167, {"GPT-5.4": 120, "Kimi K3": 40, usage.OTHER: 7}))

    def test_deepseek_harness_stream_retry_and_seed(self):
        def u(n):
            return dict(inputTokens=n, outputTokens=1, cacheReadTokens=0, cacheWriteTokens=0)

        def step(seq, kind, ident, turn=1, number=1, **data):
            return dict(seq=seq, time=SEC * 1000 + seq, type=kind, data=dict(data, turn=turn, step=number, **ident))
        rows = [dict(type="session", id="s1", seedLength=2, version=1),
                step(1, "assistant/message", dict(message=dict(id="old")), number=0, usage=u(500)),
                step(3, "assistant/attempt", dict(attemptId="x"), stream=[dict(chunk=dict(type="usage", usage=u(9)))]),
                step(4, "assistant/message", dict(message=dict(id="m1")), usage=u(20)),
                step(5, "assistant/attempt", dict(attemptId="y"), number=2, stream=[dict(chunk=dict(type="usage", usage=u(30)))]),
                step(6, "llm/retry-started", {}, number=2),
                step(7, "assistant/message", dict(message=dict(id="m2")), number=2, usage=u(40)),
                step(8, "compaction/summary", dict(compactionId="c"), usage=u(3)),
                step(9, "assistant/message", dict(message=dict(id="m3")), number=3)]
        self.write("sessions/s1/session.jsonl", *rows)
        self.write("sessions/s1/requests.jsonl", *rows)
        self.assertEqual(self.gather(("DeepSeek Harness", "sessions"))[0]["total"], 21 + 31 + 41 + 4)
        rows[0]["delegationDepth"] = 1
        self.write("sessions/s1/session.jsonl", *rows)
        self.assertEqual(self.gather(("DeepSeek Harness", "sessions"))[0]["subagentTokens"], 97)

    def test_antigravity_database_and_transcript(self):
        def call(idx, ident, when=None):
            u = pb((2, 100), (3, 12), (5, 40), (9, 5), (10, 7), (11, ident.encode()))
            return idx, pb((1, pb((4, u), (9, pb((4, pb((1, when))))), (19, b"gemini")) if when else pb((4, u))))
        steps = [(15, pb((1, pb((1, SEC + 5))), (9, pb((11, b"r2"))))), (15, None), (3, b"\xff")]
        self.database("app/conversations/one.db", dict(
            gen_metadata=(("idx", "data"), [call(0, "r1", SEC), call(1, "r2"), (2, b"\xff\xff")]),
            steps=(("step_type", "metadata"), steps), trajectory_metadata_blob=(("data",), [(pb((2, pb((1, SEC)))),)])))
        row = dict(type="PLANNER_RESPONSE", created_at=TS, input_tokens=100, output_tokens=12, cache_read_tokens=40)
        for sid in ("one", "two"):
            self.write(f"app/brain/{sid}/.system_generated/logs/transcript.jsonl", dict(row, step_index=0), dict(row, step_index=2))
        tokens, _, calls = self.gather(("Antigravity CLI", "app"))
        # The database replaces its own transcript. The other conversation only has a transcript.
        self.assertEqual(tokens["total"], 152 * 2 + 152 * 2)
        self.assertEqual(sorted(c[1][17:19] for c in calls if c[4][0] == "d"), ["00", "05"])

    def test_copilot_prefers_the_most_detailed_store(self):
        def shutdown(ident, n):
            return dict(type="session.shutdown", id=ident, timestamp=TS, data=dict(modelMetrics={
                "gpt-5.4": dict(usage=dict(inputTokens=n, outputTokens=1, cacheReadTokens=n // 2))}))
        start = dict(type="session.start", id="0", timestamp=TS, data=dict(sessionId="live"))
        self.write("session-state/live/events.jsonl", start, shutdown("1", 100), shutdown("2", 130))
        self.write("session-state/resumed/events.jsonl", dict(type="user.message", id="0", timestamp=TS), shutdown("3", 900))
        span = {"gen_ai.operation.name": "chat", "gen_ai.conversation.id": "live", "gen_ai.usage.input_tokens": 700}
        only = {"gen_ai.operation.name": "chat", "gen_ai.conversation.id": "otel", "gen_ai.usage.input_tokens": 20,
                "gen_ai.usage.output_tokens": 2, "gen_ai.usage.cache_read.input_tokens": 5}
        spans = [dict(name="chat gpt", spanId=str(i), startTime=[SEC, 0], attributes=a) for i, a in enumerate((span, only))]
        self.write("otel/a.jsonl", *spans, dict(name="invoke_agent", spanId="9", attributes=dict(only, **{
            "gen_ai.operation.name": "invoke_agent"})))
        logs = (("GitHub Copilot", "session-state"), ("GitHub Copilot", "otel"))
        self.assertEqual(self.gather(*logs)[0]["total"], 131 + 22)
        columns = ("id", "session_id", "created_at", "input_tokens", "output_tokens", "cache_read_tokens", "reasoning_tokens",
                   "token_details_json")
        details = json.dumps([dict(tokenType=k, tokenCount=n) for k, n in (("input", 60), ("output", 8))])
        self.database("session-store.db", dict(assistant_usage_events=(columns, [
            (1, "live", TS, 60, 8, 0, 3, details), (1, "other", TS, 10, 4, 0, 3, None)])))
        self.assertEqual(self.gather(("GitHub Copilot", "session-store.db"), *logs)[0]["total"], 68 + 17 + 22)

    def test_opencode_children_and_workbuddy_agents(self):
        tokens = dict(input=3, output=1, reasoning=2, cache=dict(read=7))
        user = dict(role="user", time=dict(created=SEC * 1000))
        self.database("opencode-stable.db", dict(
            session=(("id", "parent_id", "directory"), [("a", None, "/w/shop"), ("b", "a", "/w/shop")]),
            message=(("id", "session_id", "time_created", "data"), [
                ("u1", "a", SEC * 1000, json.dumps(user)), ("m1", "a", SEC * 1000, json.dumps(dict(role="assistant", tokens=tokens))),
                ("u2", "b", SEC * 1000, json.dumps(user)), ("m2", "b", SEC * 1000, json.dumps(dict(role="assistant", tokens=tokens)))]),
            part=(("id", "message_id", "data"), [("p1", "u1", json.dumps(dict(type="text", text="修一下"))),
                                               ("p2", "u2", json.dumps(dict(type="text", text="子任务")))])))
        tokens, texts, _ = self.gather(("OpenCode", "opencode-stable.db"))
        self.assertEqual((tokens["total"], tokens["subagentTokens"], texts), (26, 13, ["修一下"]))
        reply = dict(type="message", role="assistant", timestamp=SEC * 1000, usage=dict(inputTokens=5, outputTokens=1))
        self.write("projects/a/main.jsonl", dict(reply, id="1"), dict(role="user", timestamp=SEC * 1000, content="整理发票"))
        self.write("projects/a/b/nested.jsonl", dict(reply, id="1"))
        self.write("projects/a/main/subagents/agent-1.jsonl", dict(reply, id="1"), dict(role="user", timestamp=SEC * 1000, content="子任务"))
        tokens, texts, _ = self.gather(("WorkBuddy", "projects"))
        self.assertEqual((tokens["total"], tokens["subagentTokens"], texts), (18, 6, ["整理发票"]))

    def test_opencode_versions_and_forks(self):
        ms, model = SEC * 1000, "gpt-5.4"

        def said(text, after=0):
            return dict(text=text, time=dict(created=ms + after))

        def reply(n, after, provider="openai", **fields):
            return dict(fields, time=dict(created=ms + after), model=dict(id=model, providerID=provider),
                        tokens=dict(input=n, output=1, reasoning=0, cache=dict(read=5, write=0)))

        first = dict(reply(10, 1), role="assistant", modelID=model, providerID="openai")
        del first["model"]
        old = [("msg_1", "a", ms, dict(role="user", time=dict(created=ms))), ("msg_2", "a", ms + 1, first)]
        # A fork copies the rows under new ids.
        old += [("msg_8", "fork", *old[0][2:]), ("msg_9", "fork", *old[1][2:])]
        new = [("msg_1", "a", "user", ms, said("修一下\n\n[附件]")), ("msg_2", "a", "assistant", ms + 1, reply(10, 1)),
               ("msg_3", "a", "user", ms + 2, said("再快一点", 2)), ("msg_4", "a", "assistant", ms + 3, reply(20, 3)),
               ("msg_5", "a", "compaction", ms + 4, reply(3, 4)), ("msg_6", "a", "synthetic", ms + 5, said("后台任务完成", 5)),
               ("msg_7", "a", "assistant", ms + 6, reply(500, 6, "claude-agent")),
               ("msg_c1", "child", "user", ms + 7, said("子任务", 7)), ("msg_c2", "child", "assistant", ms + 8, reply(7, 8))]
        new += [("msg_f" + row[0][4:], "fork", *row[2:]) for row in new[2:5]]
        sessions = (("id", "parent_id", "directory"), [("a", None, "/w/shop"), ("fork", None, "/w/shop"), ("child", "a", "/w/shop")])
        tables = dict(
            session=sessions, message=(("id", "session_id", "time_created", "data"), [(*row[:3], json.dumps(row[3])) for row in old]),
            part=(("id", "message_id", "data"), [("p" + mid, mid, json.dumps(dict(type="text", text="修一下"))) for mid in ("msg_1", "msg_8")]),
            session_v2=sessions, session_message=(("id", "session_id", "type", "time_created", "data"),
                                                  [(*row[:4], json.dumps(row[4])) for row in new]))
        self.database("upgraded.db", tables)
        for name in ("OpenCode", "Kilo CLI", "MiMo Code"):
            with self.subTest(name):
                tokens, texts, calls = self.gather((name, "upgraded.db"))
                self.assertEqual((tokens["total"], tokens["subagentTokens"], texts), (16 + 26 + 9 + 13, 13, ["修一下", "再快一点"]))
                self.assertTrue(all(call[-1].get("usdNano") for call in calls))
        # The same history in the files of the first version.
        for mid, sid, _, data in old[:2]:
            self.write(f"opencode/storage/message/{sid}/{mid}.json", data)
        self.write("opencode/storage/part/msg_1/p.json", dict(type="text", text="修一下"))
        self.database("opencode/opencode.db", dict(session_v2=sessions, session_message=tables["session_message"]))
        tokens, texts, _ = self.gather(("OpenCode", "opencode/opencode.db"), ("OpenCode", "opencode/storage"))
        self.assertEqual((tokens["total"], texts[-1]), (64, "再快一点"))

    def test_one_assistant_running_another(self):
        """Both log the calls. Count them once, and quote the side where the person typed."""
        said = dict(type="user", timestamp=TS, message=dict(role="user", content="<user>\n修一下\n</user>\n<assistant>"))
        reply = dict(type="assistant", timestamp=TS, requestId="r", message=dict(id="m", role="assistant", usage=dict(input_tokens=9)))
        self.write("projects/p/a.jsonl", *(dict(row, entrypoint="opencode") for row in (said, reply)))
        tokens, texts, _ = self.gather(("Claude Code", "."))
        self.assertEqual((tokens["total"], texts), (9, []))
        for provider, n in (("claude-cli", 0), ("codex-cli", 0), ("my-agent", 1)):
            row = dict(type="message", id="1", timestamp=TS, message=dict(
                role="assistant", api="cli", provider=provider, usage=dict(totalTokens=10)))
            self.assertEqual(len(meter("OpenClaw", row)), n, provider)

    def test_short_identifiers_repeat_between_sessions(self):
        """Equal ids from two machines or sessions are different calls. Copies of one call still match."""
        def reply(ident, when):
            return dict(id=ident, timestamp=when, message=dict(role="assistant", usage=dict(totalTokens=10, inputTokens=9, outputTokens=1)))
        for rt in ("Pi", "OpenClaw", "Command Code"):
            with self.subTest(rt):
                a, b = meter(rt, reply("1f3a", TS), sid="a"), meter(rt, reply("1f3a", "2025-12-03T00:00:00Z"), sid="b")
                self.assertEqual(usage.aggregate(a + b + a, 2025, timezone.utc)["total"], 20)
                self.assertEqual(meter(rt, reply("1f3a", TS), sid="fork")[0][2], a[0][2])
        trae = [dict(id=i, session_id="s", usage_time=SEC, extra_info=dict(input_token=10)) for i in (1, 2)]
        self.assertEqual(len(meter("Trae", *trae, *trae)), 2)
        # Without any id, equal calls in one file are numbered so that a second copy of the file still matches.
        blank = reply(None, TS)
        self.assertEqual([r[2] for r in meter("Pi", blank, blank)], [r[2] for r in meter("Pi", blank, blank)])
        self.assertEqual(len(meter("Pi", blank, blank)), 2)

    def test_cached_input_is_not_added_twice(self):
        gross = dict(role="assistant", timestamp=TS, usage=dict(prompt_tokens=100, completion_tokens=10, cached_tokens=60))
        self.assertEqual(meter("WorkBuddy", gross)[0][3], 110)
        for when, n in ((SEC * 1000, 110), (TS, 110), ("2025-06-01T00:00:00Z", 170)):
            row = dict(say="api_req_started", timestamp=when, text=json.dumps(dict(tokensIn=100, tokensOut=10, cacheReads=60)))
            self.assertEqual(meter("Kilo Code", row)[0][3], n, when)

    def test_claude_sidechains_and_advisor(self):
        def reply(ident, n, **fields):
            return dict(fields, type="assistant", timestamp=TS, requestId="r" + ident, message=dict(
                id=ident, role="assistant", usage=dict(input_tokens=n, output_tokens=0)))
        advised = reply("m1", 10)
        advised["message"]["usage"]["iterations"] = [dict(type="message", input_tokens=10),
                                                     dict(type="advisor_message", model="claude-opus-4-6", input_tokens=30)]
        typed = dict(type="user", timestamp=TS, message=dict(role="user", content="补一个测试"))
        self.write("projects/p/main.jsonl", typed, advised, advised, reply("m2", 5, isSidechain=True))
        self.write("projects/p/main/subagents/agent-1.jsonl", dict(typed, isSidechain=True), reply("m2", 5, isSidechain=True),
                   reply("m3", 7, isSidechain=True))
        self.write("projects/p/main/subagents/workflows/w1/agent-2.jsonl", reply("m4", 2, isSidechain=True))
        self.write("projects/p/main/tool-results/copy.jsonl", reply("m9", 900))
        tokens, texts, _ = self.gather(("Claude Code", "."))
        self.assertEqual((tokens["total"], tokens["subagentTokens"], texts), (54, 14, ["补一个测试"]))


if __name__ == "__main__":
    unittest.main()
