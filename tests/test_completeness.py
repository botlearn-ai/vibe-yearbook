"""What a Token total covers: deleted logs, daily totals, empty months and the page that explains them."""
import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect
import completeness
import render
import usage

YEAR = 2025


def noon(day):
    """The client files calls under the local day of the machine."""
    return datetime.fromisoformat(f"{YEAR}-{day}T12:00:00").astimezone().isoformat()


def reply(day, n):
    return dict(type="assistant", timestamp=noon(day), requestId=day, message=dict(
        id="m" + day, role="assistant", model="claude-opus-4-6", usage=dict(input_tokens=n, output_tokens=0)))


class CompletenessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def write(self, rows, daily, **fields):
        folder = self.root/"claude/projects/p"
        folder.mkdir(parents=True, exist_ok=True)
        (folder/"a.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        doc = dict(dict(firstSessionDate=f"{YEAR}-01-08T00:00:00Z", lastComputedDate=f"{YEAR}-11-30", dailyModelTokens=[
            dict(date=f"{YEAR}-{day}", tokensByModel=models) for day, models in daily.items()]), **fields)
        (self.root/"claude/stats-cache.json").write_text(json.dumps(doc), encoding="utf-8")

    def gather(self, tz=None, source=None):
        args = argparse.Namespace(year=YEAR, tz="local", source=source, device="A", jobs=1)
        calls = []
        _, coverage = collect.gather(args, tz, [("Claude Code", self.root/"claude")], None, calls)
        return usage.aggregate(calls, YEAR, tz), coverage, calls

    def test_daily_totals_fill_only_what_is_missing(self):
        rows = [reply(f"11-{d}", 100 * d) for d in range(11, 16)] + [reply("11-10", 40)]
        daily = {f"11-{d}": {"a": 60 * d, "b": 40 * d} for d in range(11, 16)}
        daily.update({"07-01": {"a": 700}, "11-10": {"a": 100}, "11-09": {"a": 0}})
        self.write(rows, daily, modelUsage=dict(a=dict(inputTokens=5000, outputTokens=5000, cacheReadInputTokens=2000)))
        tokens, coverage, calls = self.gather()
        self.assertEqual(tokens["total"], sum(100 * d for d in range(11, 16)) + 40 + 60 + 700)
        self.assertEqual((tokens["dailySummaryTokens"], tokens["monthly"][6]), (760, 700))
        facts = coverage["sources"][0]["daily_totals"]
        self.assertEqual((facts["added_days"], facts["equal_days"]), (2, "5/6"))
        self.assertEqual((facts["undated_tokens"], facts["undated_before"]), (12000 - 6500 - 800, f"{YEAR}-07-01"))
        # Two exports of one machine: the one that still has more of the logs leaves a smaller remainder.
        older = [r[:3] + [9999] + r[4:] if r[-1] == {"daily": True} else r for r in calls]
        for merged in (calls + older, older + calls):
            self.assertEqual(usage.aggregate(merged, YEAR, None), tokens)

    def test_daily_totals_keep_their_models(self):
        rows = [reply(f"11-{d}", 100) for d in range(11, 16)] + [reply("11-10", 40)]
        daily = {f"11-{d}": {"claude-opus-4-6": 100} for d in range(11, 16)}
        daily["11-10"] = {"claude-opus-4-6": 70, "claude-haiku-4-5-20251001": 30, "acme-secret": 5}
        self.write(rows, daily)
        tokens, _, calls = self.gather()
        self.assertEqual(tokens["models"], {"Claude Opus 4.6": 570, "Claude Haiku 4.5": 30, usage.OTHER: 5})
        self.assertNotIn("acme", json.dumps(calls))

    def test_daily_totals_need_evidence(self):
        """An old version left the cache out of its totals. Never mix two ways of counting."""
        rows = [reply(f"11-{d}", 1000) for d in range(11, 21)]
        daily = dict({f"11-{d}": {"a": 30} for d in range(11, 21)}, **{"07-01": {"a": 700}})
        for version in (None, 6):
            self.write(rows, daily, dailyModelTokensVersion=version)
            tokens, coverage, _ = self.gather()
            self.assertEqual(tokens["total"], 10000)
            self.assertEqual(coverage["sources"][0]["daily_totals"]["unverified_tokens"], 700)
        # Without any day to compare, only a version that was checked before is good enough.
        for version, total in ((5, None), (6, 700)):
            self.write([], {"07-01": {"a": 700}}, dailyModelTokensVersion=version)
            self.assertEqual((self.gather()[0] or {}).get("total"), total)

    def test_daily_totals_at_the_edges(self):
        today = datetime.now().astimezone().date()
        self.write([], {"01-01": {"a": 1}, "07-01": {"a": 20}, "12-31": {"a": 300}}, dailyModelTokensVersion=6)
        self.assertEqual(self.gather()[0]["total"], 321)
        self.assertEqual(self.gather(timezone.utc)[0]["total"], 20)  # The first and last day can belong to two years.
        doc = json.loads((self.root/"claude/stats-cache.json").read_bytes())
        doc["dailyModelTokens"] = [dict(date=(today + timedelta(days=d)).isoformat(), tokensByModel=dict(a=5)) for d in (0, 1)]
        (self.root/"claude/stats-cache.json").write_text(json.dumps(doc))
        with mock.patch.dict(globals(), YEAR=today.year):
            self.assertIsNone(self.gather()[0])  # Today still has its logs.
        (self.root/"claude/stats-cache.json").write_text("{")
        self.assertEqual(self.gather()[1]["sources"][0]["errors"], {"unreadable_daily_totals": 1})

    def test_months_without_usage_and_scopes(self):
        def row(rt, day, key, n, **extra):
            return [rt, f"{YEAR}-{day}T00:00:00+00:00", key * 32, n] + ([extra] if extra else [])
        rows = [row("Codex", "02-01", "a", 10), row("Codex", "05-01", "b", 30, scope="sub"), row("Pi", "03-01", "c", 5, scope="auto"),
                row("Claude Code", "04-01", "d", 7, daily=True), {"unread": "e" * 32}]
        events = [dict(runtime=rt, ts=f"{YEAR}-{day}T00:00:00+00:00") for rt, day in (("Codex", "01-05"), ("Cursor", "06-01"), ("Pi", "03-02"))]
        cutoff = datetime(YEAR + 1, 1, 1, tzinfo=timezone.utc)
        with mock.patch.dict(os.environ, TOKSCALE_CONFIG_DIR=str(self.root)):
            facts = completeness.describe(rows, events, YEAR, timezone.utc, cutoff)
        self.assertEqual(facts, dict(unreadFiles=1, agents={
            "Codex": dict(tokens=40, calls=2, first=f"{YEAR}-02-01", last=f"{YEAR}-05-01", subagentTokens=30, monthsWithoutUsage=[1, 3, 4]),
            "Pi": dict(tokens=5, calls=1, first=f"{YEAR}-03-01", last=f"{YEAR}-03-01", automaticTokens=5),
            "Claude Code": dict(tokens=7, calls=0, first=f"{YEAR}-04-01", last=f"{YEAR}-04-01", dailySummaryTokens=7),
            "Cursor": dict(tokens=0, calls=0, monthsWithoutUsage=[6])}))

    def test_cross_check_with_local_tokscale(self):
        def day(d, *sums):
            return dict(date=str(date(YEAR, 3, d)), sourceBreakdown=[[name, dict(tokens=n, cost=1)] for name, n in sums])
        (self.root/"cache").mkdir()
        cache = self.root/"cache/tui-data-cache.json"
        cache.write_text(json.dumps(dict(data=dict(daily=[
            day(1, ("codex", dict(input=90, output=10)), ("claude", 40)), day(2, ("codex", 5)), day(3, ("codex", 7000))]))))
        rows = [["Codex", noon("03-01"), "a" * 32, 100], ["Codex", noon("03-02"), "b" * 32, 4], ["Codex", noon("03-03"), "c" * 32, 900],
                ["Claude Code", noon("03-01"), "d" * 32, 40], ["Claude Code", noon("03-02"), "e" * 32, 800, dict(daily=True)]]
        cutoff = datetime(YEAR + 1, 1, 1, tzinfo=timezone.utc)
        with mock.patch.dict(os.environ, TOKSCALE_CONFIG_DIR=str(self.root)):
            facts = completeness.describe(rows, [], YEAR, None, cutoff)["tokscale"]
            # Its last day was still running. The days of another time zone cannot be compared.
            self.assertEqual(facts, dict(through=f"{YEAR}-03-02", agents={
                "Claude Code": dict(here=40, tokscale=40), "Codex": dict(here=104, tokscale=105)}))
            self.assertNotIn("tokscale", completeness.describe(rows, [], YEAR, timezone.utc, cutoff))
            # A chosen source must not reveal the other assistants on this machine.
            self.write([reply("03-01", 40)], {})
            for source, shown in ((None, True), (["claude=claude"], False)):
                self.assertEqual("tokscale" in self.gather(source=source)[1]["usage"], shown)
            for damaged in ("{", "[]", '{"data":{"daily":[]}}', '{"data":{"daily":[{"date":"x"}]}}'):
                cache.write_text(damaged)
                self.assertNotIn("tokscale", completeness.describe(rows, [], YEAR, None, cutoff))

    def test_page_separates_coverage_from_price(self):
        base = dict(agents={"Codex": 6000, "Claude Code": 4000}, models={"GPT-5.4": 6000, "Claude Opus 4.6": 4000},
                    peakDay=f"{YEAR}-07-12", peak=3500, total=10000)
        note = render.token_page(dict(base, pricedTokens=7800, usdNano=10**10, subagentTokens=1500, automaticTokens=300,
                                      dailySummaryTokens=2200, unreadLogs=3))["tokenNote"]
        for part in ("子代理和自动任务占 18%", "2.20K 来自 Claude Code 的每日汇总", "3 处日志没能读完整", "其中 78.0%"):
            self.assertIn(part, note)
        self.assertLess(note.index("每日汇总"), note.index("78.0%"))
        self.assertEqual(render.token_page(base)["tokenNote"], "这里只算有记录的用量，也算上了缓存。")
        self.assertIn("子代理占不到 1%", render.token_page(dict(base, subagentTokens=9))["tokenNote"])
        public = usage.public(dict(base, monthly=[0] * 6 + [10000] + [0] * 5, subagentTokens=1500, unreadLogs=3, path="/private"), YEAR)
        self.assertEqual({k: public.get(k) for k in ("subagentTokens", "unreadLogs", "path", "dailySummaryTokens")},
                         dict(subagentTokens=1500, unreadLogs=3, path=None, dailySummaryTokens=None))
        for wrong in (dict(subagentTokens=10001), dict(unreadLogs=-1), dict(dailySummaryTokens="1")):
            with self.assertRaises(ValueError):
                usage.public(dict(base, monthly=[0] * 6 + [10000] + [0] * 5, **wrong), YEAR)


if __name__ == "__main__":
    unittest.main()
