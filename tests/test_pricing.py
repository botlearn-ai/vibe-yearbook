"""Synthetic API equivalents. No profile or internet access."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect
import pricing
import render
import usage

TS = "2025-02-01T00:00:00Z"


def meter(rt, rows):
    m = usage.Meter(rt, collect.stamp, 2025, timezone.utc, datetime(2026, 1, 1, tzinfo=timezone.utc))
    for row in rows:
        m.observe(row, "s")
    return [r for _, r in m.calls]


class PriceTests(unittest.TestCase):
    def test_catalog_and_tiers(self):
        for model in ("openai/gpt-5.4", "anthropic/claude-sonnet-4.6", "deepseek-chat", "glm-4.7",
                      "MiniMax-M2.5", "qwen-plus", "kimi-k2.5", "gemini-2.5-pro", "doubao-seed-2-0-pro-260215"):
            self.assertIsNotNone(pricing.lookup(model), model)
        self.assertIsNone(pricing.lookup("my-gpt-5.4-not-real"))
        for model, table in pricing.RATES.items():
            self.assertEqual(table[0][0], 0)
            for threshold, rates in table:
                n = threshold + 1
                self.assertGreater(pricing.quote(table, n + 1, n, 0, 1), 0, model)
                self.assertTrue(all(r is None or r >= 0 for r in rates))
        table = pricing.lookup("gpt-5.4")
        self.assertEqual(pricing.quote(table, 272001, 272000, 0, 1), 272000*2500 + 15000)
        self.assertEqual(pricing.quote(table, 272002, 272000, 1, 1), 272000*5000 + 500 + 22500)
        self.assertEqual(pricing.quote(pricing.lookup("qwen-plus"), 11, 9, 0, 2, reasoning=1), 8800)

    def test_all_sources_with_model_and_breakdown(self):
        chat = dict(usage=dict(input_tokens=3, output_tokens=1))
        native = dict(usage=dict(input=3, output=1))
        api = dict(say="api_req_started", text=json.dumps(dict(tokensIn=3, tokensOut=1)), timestamp=1738368000000)
        data = {
            "Codex": dict(type="token_usage_record", payload=dict(
                model="gpt-5.4", usage=dict(chat["usage"], cached_input_tokens=0))),
            "Claude Code": chat, "OpenClaw": native, "Pi": native, "DeepSeek Harness": native,
            "Kimi Code": dict(type="usage.record", usageScope="turn", usage=dict(inputOther=3, output=1)),
            "Gemini CLI": dict(tokens=dict(input=3, output=1)),
            "Cursor": dict(tokenUsage=dict(inputTokens="3", outputTokens=1)),
            "Trae": dict(session_id="s", usage_time=1738368000, extra_info=dict(input_token=3, output_token=1)),
            "GitHub Copilot": dict(created_at=TS, input_tokens=3, output_tokens=1),
            "Kiro": dict(request_start_timestamp_ms=1738368000000, input_tokens=3, output_tokens=1),
            "Antigravity CLI": dict(created_at=TS, type="PLANNER_RESPONSE", input_tokens=3, output_tokens=1),
            "Qwen Code": dict(usageMetadata=dict(promptTokenCount=3, candidatesTokenCount=1)),
            "Junie": dict(timestampMs=1738368000000, event=dict(agentEvent=dict(kind="LlmResponseMetadataEvent",
                          modelUsage=[dict(model="gpt-5.4", inputTokens=3, outputTokens=1)]))),
            **dict.fromkeys(("WorkBuddy", "CodeBuddy", "Qoder"), chat),
            **dict.fromkeys(("Cline", "Roo Code", "Kilo Code"), api),
            **dict.fromkeys(("OpenCode", "Kilo CLI", "MiMo Code"), dict(tokens=dict(input=3, output=1))),
            **dict.fromkeys(("Amp", "Command Code"), dict(usage=dict(inputTokens=3, outputTokens=1))),
        }
        # Hermes keeps one sum for each session. Price tiers depend on single calls, so only its own amount counts.
        self.assertEqual(set(data), set(usage.SOURCES) - {"Hermes"})
        self.assertEqual(meter("Hermes", [dict(native, timestamp=TS, model="gpt-5.4")])[0][3:], [4])
        priced = dict(usage=dict(native["usage"], cost=dict(total=0.5)))
        self.assertEqual(meter("Hermes", [dict(priced, timestamp=TS)])[0][-1], {"loggedNano": 500000000})
        for rt, event in data.items():
            with self.subTest(rt=rt):
                row = dict(timestamp=TS, role="assistant", model="openai/gpt-5.4")
                row.update(event)
                result = meter(rt, [row])
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0][-1], {"usdNano": 22500})

    def test_duplicate_and_missing_cache(self):
        u = dict(input_tokens=100, output_tokens=10)
        a = dict(type="event_msg", timestamp=TS, payload=dict(type="token_count", info=dict(last_token_usage=u)))
        b = dict(type="token_usage_record", timestamp=TS, payload=dict(model="gpt-5.4", response_id="r",
                 usage=dict(u, cached_input_tokens=90)))
        for pair in ((a, b), (b, a)):
            rows = meter("Codex", pair)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][-1], {"usdNano": 197500})
        self.assertEqual(pricing.estimate("Codex", {}, 110, "gpt-5.4", u), 0)
        self.assertEqual(pricing.estimate("Cursor", dict(model="gpt-5", tokenUsage=dict(inputTokens=110)), 110), 0)

    def test_token_copy_uses_recorded_facts(self):
        data = dict(agents={"Codex": 6000, "Claude Code": 4000}, peakDay="2025-07-12",
                    peak=3500, total=10000, pricedTokens=9190, usdNano=256830000000)
        page = render.token_page(data)
        self.assertIn("7 月 12 日", page["title"])
        self.assertIn("3.50K Token", page["title"])
        self.assertIn("Codex 占 60%", page["body"])
        self.assertTrue(page["tokenValue"].startswith("价值约 ¥"))
        self.assertIn("91.9%", page["tokenNote"])
        self.assertNotIn("quote", page)
        single = render.token_page(dict(data, agents={"Codex": 10000}, peak=10000, pricedTokens=0))
        self.assertIn("留下了用量记录", single["title"])
        self.assertNotIn("100%", single["body"])
        self.assertNotIn("价值", single["body"])
        imported = render.token_page(dict(data, source="tokscale"))
        self.assertIn("Tokscale", imported["tokenNote"])

    def test_logged_fallback_and_currency(self):
        row = dict(timestamp=TS, role="assistant", cost=1, tokens=dict(input=3, output=1))
        direct = meter("OpenCode", [dict(row, modelID="gpt-5.4")])
        self.assertEqual(direct[0][-1], {"usdNano": 22500})
        stats = usage.aggregate(meter("OpenCode", [row]), 2025, timezone.utc)
        page = render.token_page(usage.public(stats, 2025))
        self.assertIn("含工具记录金额", page["tokenNote"])
        self.assertIn("价值约 ¥", page["body"])
        self.assertIn("/ $1.00", page["body"])
        self.assertNotIn("tokenValue", render.token_page(dict(stats, pricedTokens=1)))
        self.assertIn("部分用量", render.token_page(dict(stats, pricedTokens=2))["body"])
