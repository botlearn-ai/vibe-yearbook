"""Only synthetic assistant events, no access to user profiles."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from contextlib import closing

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import collect
import render
import usage

TS = "2025-03-01T03:00:00Z"
EXPORTED = "2025-03-01T03:00:00+00:00"


def snapshot(total, last=None):
    info = {"total_token_usage": {"total_tokens": total}}
    if last:
        info["last_token_usage"] = dict(input_tokens=last-1, output_tokens=1,
                                        cached_input_tokens=3, reasoning_output_tokens=1)
    return dict(timestamp=TS, type="event_msg", payload=dict(type="token_count", info=info))


class UsageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def write(self, file, *rows):
        (self.root / file).write_text("".join(json.dumps(r)+"\n" for r in rows))

    def prepare(self, *args, work="work"):
        cmd = [sys.executable, "-B", SCRIPTS/"prepare.py", "--year", "2025", "--work", work,
               "--tz=+08:00", *args]
        proc = subprocess.run(cmd, cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads((self.root/work/"analysis/stats.json").read_bytes())

    def test_five_adapters_cache_and_device_copies(self):
        self.write("codex.jsonl", dict(type="session_meta", payload=dict(id="private-id")),
                   snapshot(900, 10), snapshot(900, 10), snapshot(915), snapshot(0))
        self.write("cc.jsonl", *(dict(timestamp=TS, requestId="private-id",
                                      message=dict(role="assistant", id="private-message",
                                                   usage=dict(input_tokens=30, output_tokens=n,
                                                              cache_read_input_tokens=8,
                                                              cache_creation_input_tokens=2)))
                                 for n in (2, 5)))
        self.write("wire.jsonl", dict(timestamp=TS, message=dict(type="TurnBegin", payload=dict(user_input="Hi"))),
                   dict(timestamp=TS, message=dict(type="StatusUpdate",
                        payload=dict(token_usage=dict(input_other=3, output=6, input_cache_read=1)))),
                   dict(time=1740798000000, type="usage.record", usageScope="turn", usage=dict(inputOther=20)),
                   dict(time=1740798000000, type="usage.record", usageScope="session", usage=dict(inputOther=900)))
        self.write("chat.json", dict(sessionId="test", messages=[
            dict(type="gemini", timestamp=TS, tokens=dict(input=90, output=8, cached=60, thoughts=2, total=100))]))
        self.write("oc.jsonl", dict(timestamp=TS, type="message", id="evt",
                   message=dict(role="assistant", usage=dict(input=4, output=6, cacheRead=20, cacheWrite=5))))
        flags = ["--jobs", "2"]
        for src in ("cc=cc.jsonl", "codex=codex.jsonl", "kimi=wire.jsonl", "gemini=chat.json", "openclaw=oc.jsonl"):
            flags += ["--source", src]
        stats = self.prepare(*flags)
        self.assertEqual(stats["messages"], 1)
        tokens = stats["tokens"]
        self.assertEqual(tokens["agents"], {"Codex": 25, "Claude Code": 45, "Kimi Code": 30,
                                            "Gemini CLI": 100, "OpenClaw": 35})
        self.assertEqual(tokens["total"], 235)
        self.assertEqual(tokens["monthly"][2], 235)
        self.assertEqual(tokens["peakDay"], "2025-03-01")
        self.assertEqual(self.prepare(*flags), stats)
        sidecar = self.root/"work/local/usage.jsonl"
        self.assertNotIn("private", sidecar.read_text())
        self.assertNotIn("Hi", sidecar.read_text())
        self.assertNotIn("private", json.dumps(stats))
        args = ("--inputs", "work/local/events.jsonl")
        self.assertNotIn("tokens", self.prepare(*args, work="merged"))
        self.assertEqual(self.prepare(*args, "--usage", sidecar, "--usage", sidecar, work="merged"), stats)
        sidecar.write_text("")
        self.assertNotIn("tokens", self.prepare(*args, "--usage", sidecar, work="merged"))

    def test_openclaw_cross_store_and_background_turn(self):
        rows = [dict(type="message", id=str(i), timestamp=TS, message=msg) for i, msg in enumerate([
            dict(role="user", content="Read HEARTBEAT.md if it exists"),
            dict(role="assistant", usage=dict(totalTokens=999)),
            dict(role="user", content="Hello"),
            dict(role="assistant", usage=dict(totalTokens=42)),
            dict(role="assistant", idempotencyKey="codex-app-server:thread:turn:assistant",
                 usage=dict(totalTokens=200)),
            dict(role="assistant", model="delivery-mirror", usage=dict(totalTokens=100))])]
        self.write("s.jsonl", *rows)
        with closing(sqlite3.connect(self.root/"oc.db")) as db:
            db.execute("CREATE TABLE session_windows(session_id, session_key)")
            db.execute("INSERT INTO session_windows VALUES ('s', 'agent:main:main')")
            db.execute("CREATE TABLE transcript_events(session_id, event_json, created_at, message_role)")
            db.executemany("INSERT INTO transcript_events VALUES ('s',?,?,?)",
                           [(json.dumps(r), TS, r["message"]["role"]) for r in rows])
            db.commit()
        flags = ("--source", "openclaw=oc.db")
        tokens = self.prepare(*flags)["tokens"]
        self.assertEqual((tokens["total"], tokens["automaticTokens"]), (1041, 999))
        stats = self.prepare(*flags, "--source", "openclaw=s.jsonl")
        self.assertEqual(stats["tokens"], tokens)
        self.assertEqual(stats["messages"], 1)

    def test_cross_year_and_invalid_counts(self):
        meter = usage.Meter("Codex", collect.stamp, 2025, timezone.utc, datetime(2026,1,1,tzinfo=timezone.utc))
        meter.observe(dict(snapshot(800), timestamp="2024-12-31T23:59:00Z"), "a")
        meter.observe(snapshot(820), "a")
        meter.observe(snapshot(900), "b")
        meter.observe(snapshot(12), "b")
        for n in (True, -1, 0.25, 2**60):
            meter.observe(snapshot(n), "a")
        self.assertEqual([r[-1] for _, r in meter.calls], [20])
        self.assertEqual(meter.skips["invalid"], 4)

    def test_codex_response_and_snapshot(self):
        response = dict(type="token_usage_record", timestamp=TS,
                        payload=dict(response_id="resp1", usage=dict(total_tokens=10)))
        for pair in ((response, snapshot(100, 10)), (snapshot(100, 10), response)):
            meter = usage.Meter("Codex", collect.stamp, 2025, timezone.utc, datetime(2026,1,1,tzinfo=timezone.utc))
            for row in (*pair, response, snapshot(110, 10)):
                meter.observe(row, "s")
            self.assertEqual(sum(r[-1] for _, r in meter.calls), 20)

    def test_cache_subtotals_and_delayed_snapshot(self):
        meter = usage.Meter("Claude Code", collect.stamp, 2025, timezone.utc, datetime(2026,1,1,tzinfo=timezone.utc))
        counters = dict(input_tokens=3, output_tokens=4, cache_creation=dict(ephemeral_5m_input_tokens=7,
                                                                            ephemeral_1h_input_tokens=8))
        for i in range(2):
            meter.observe(dict(type="assistant", timestamp=TS, message=dict(id=str(i), usage=counters)), "s")
            counters["cache_creation_input_tokens"] = 15
        self.assertEqual([r[-1] for _, r in meter.calls], [22, 22])
        meter = usage.Meter("Codex", collect.stamp, 2025, timezone.utc, datetime(2026,1,1,tzinfo=timezone.utc))
        meter.observe(dict(type="token_usage_record", timestamp=TS,
                           payload=dict(response_id="response", usage=dict(input_tokens=15, output_tokens=1))), "s")
        meter.observe(dict(type="event_msg", payload=dict(type="task_complete")), "s")
        meter.observe(dict(snapshot(200, 16), timestamp="2025-03-01T03:01:01Z"), "s")
        self.assertEqual(len(meter.calls), 1)

    def test_page_is_optional_and_does_not_expose_call_keys(self):
        examples = SCRIPTS.parent / "examples"
        stats = json.loads((examples/"persona-stats.json").read_bytes())
        story = render.validate_story(json.loads((examples/"persona-story.json").read_bytes()), stats["year"])
        template = render.ASSETS/"atlas.html"
        html = render.assemble(template, render.validate_stats(stats), story)
        self.assertNotIn('"tokenChart":true', html)
        stats["tokens"] = dict(total=9, peakDay="2026-01-01", peak=9, monthly=[9]+[0]*11,
                               agents={"Claude Code": 9}, private="SECRET-REQUEST")
        html = render.assemble(template, render.validate_stats(stats), story)
        self.assertIn('"tokenChart":true', html)
        self.assertNotIn("SECRET-REQUEST", html)

    def test_token_page_closes_with_award_after_growth_and_outlook(self):
        examples = SCRIPTS.parent / "examples"
        stats = json.loads((examples/"show-stats.json").read_bytes())
        story = render.validate_story(json.loads((examples/"show.json").read_bytes()), stats["year"])
        tokens = dict(total=9, peakDay="2025-01-05", peak=9, monthly=[9]+[0]*11, agents={"Codex":9})

        def scenes(chapters, data):
            html = render.assemble(render.ASSETS/"atlas.html", render.validate_stats(data),
                                   dict(story, chapters=chapters))
            raw = html.split('<script id="data" type="application/json">')[1].split("</script>")[0]
            return ["tokens" if c.get("tokenChart") else c["scene"] for c in json.loads(raw)[1]["chapters"]]

        original = story["chapters"]
        before = scenes(original, stats)
        self.assertEqual(before[-3:], ["growth", "epithet", "promises"])
        without = [c for c in original if c["art"] != "epithet"]
        expected = before[:-3] + ["growth", "promises", "tokens"]
        self.assertEqual(scenes(without, dict(stats, tokens=tokens)), expected)
        for pages in (original, without + [original[-2]]):
            self.assertEqual(scenes(pages, dict(stats, tokens=tokens)), expected + ["epithet"])
        self.assertEqual(scenes(original, stats), before)

    def test_compact_units_and_rounding(self):
        for n, label in [(0, "0"), (999, "999"), (1000, "1.00K"), (1005, "1.01K"),
                         (999994, "999.99K"), (999995, "1.00M"), (1234567890, "1.23B"),
                         (10**12, "1.00T"), (2**53 - 1, "9.01P")]:
            self.assertEqual(render.token_label(n), label)

    def test_priced_turns_in_prepare(self):
        self.write("codex.jsonl", dict(type="turn_context", payload=dict(model="gpt-5.4")),
                   snapshot(10, 10), snapshot(10, 10),
                   dict(type="turn_context", payload=dict(model="private")), snapshot(20, 10))
        self.write("cc.jsonl", dict(timestamp=TS, message=dict(role="user", content="Hi there")),
                   dict(timestamp=TS, message=dict(role="assistant", model="claude-sonnet-4-5-20250929",
                        usage=dict(input_tokens=1, output_tokens=1, cache_read_input_tokens=1,
                                   cache_creation_input_tokens=2, cache_creation=dict(ephemeral_1h_input_tokens=1)))))
        stats = self.prepare("--source", "codex=codex.jsonl", "--source", "cc=cc.jsonl")
        t = stats["tokens"]
        self.assertEqual((t["total"], t["pricedTokens"]), (25, 15))
        self.assertEqual(t["usdNano"], 6*2500 + 3*250 + 15000 + 3000 + 15000 + 300 + 3750 + 6000)
        self.assertEqual(t["models"], {"GPT-5.4": 10, "Claude Sonnet 4.5": 5, usage.OTHER: 10})
        self.assertIn("不足 $0.01", render.token_page(t)["body"])
        self.assertIn("60.0%", render.token_page(t)["tokenNote"])
        sidecar = (self.root/"work/local/usage.jsonl").read_text()
        for name in ("private", "gpt-5", "claude-sonnet"):
            self.assertNotIn(name, sidecar)

    def test_estimates_follow_dedup_and_fallback(self):
        row = ["Codex", EXPORTED, "a"*32, 100]
        priced = row + [{"usdNano": 1_235_000_000}]
        t = usage.aggregate([row, priced, priced], 2025, timezone.utc)
        self.assertEqual(t["pricedTokens"], 100)
        self.assertIn("$1.24", render.token_page(t)["body"])
        t = usage.aggregate([priced, row[:3]+[101]], 2025, timezone.utc)
        self.assertNotIn("usdNano", t)
        self.assertNotIn("费用", render.token_page(t)["body"])
        with self.assertRaises(ValueError):
            usage.aggregate([row + [{"usdNano": -1}]], 2025, timezone.utc)

    def test_models_across_exports(self):
        def total(*rows):
            return usage.aggregate(rows, 2025, timezone.utc).get("models")
        older = ["Codex", EXPORTED, "a"*32, 100]
        named = older + [{"model": "GPT-5.4"}]
        self.assertIsNone(total(older))
        for rows in ((older, named), (named, older), (named, named), (older[:3] + [90], named)):
            self.assertEqual(total(*rows), {"GPT-5.4": 100})
        self.assertEqual(total(named, ["Pi", EXPORTED, "b"*32, 7, {"model": "acme-secret"}]), {"GPT-5.4": 100, usage.OTHER: 7})
        # The remainder of a day names several models. Never more than the day has left.
        day = ["Claude Code", EXPORTED, "c"*32, 50, {"daily": True, "model": {"Claude Opus 4.6": 30, "acme-secret": 20}}]
        self.assertEqual(total(day), {"Claude Opus 4.6": 30, usage.OTHER: 20})
        for rows in ((day, day[:3] + [25, {"daily": True}]), (day[:3] + [25, {"daily": True}], day)):
            self.assertEqual(total(named, *rows), {"GPT-5.4": 100, usage.OTHER: 25})
        for wrong in ({"GPT-5.4": -1}, {"GPT-5.4": "9"}, ["GPT-5.4"]):
            with self.assertRaises((ValueError, TypeError)):
                total(older + [{"model": wrong}])

    def test_graph_partial_estimate(self):
        clients = [dict(client="codex", modelId="gpt-5.4-high", tokens=dict(input=10), cost=1.25),
                   dict(client="unknown", modelId=["x"], tokens=dict(output=11), cost=1, costIsComplete=False)]
        self.write("graph.json", dict(contributions=[dict(date="2025-02-03", totals=dict(tokens=21, cost=2.25),
                                                        clients=clients)]))
        t = usage.graph(self.root/"graph.json", 2025)
        self.assertEqual((t["pricedTokens"], t["usdNano"]), (10, 1_250_000_000))
        self.assertEqual(t["models"], {"GPT-5.4": 10, usage.OTHER: 11})

    def test_public_projection(self):
        tokens = usage.aggregate([["Codex", EXPORTED, "a"*32, 12]], 2025, timezone.utc)
        self.assertEqual(usage.public(dict(tokens, extra="private"), 2025), tokens)
        self.assertEqual(usage.public(dict(tokens, models={"GPT-5.4": 5, "private": 7}), 2025)["models"], {"GPT-5.4": 5, usage.OTHER: 7})
        self.assertNotIn("models", usage.public(dict(tokens, models={"private": 12}), 2025))
        for invalid in (dict(total=1), dict(peak=0), dict(agents={"private":12}), dict(peakDay="2024-03-01"), dict(models={"GPT-5.4": 11})):
            with self.assertRaises(ValueError):
                usage.public(dict(tokens, **invalid), 2025)
