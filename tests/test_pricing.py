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


def plain(text):
    """Without the marks that keep a model name or a date on one line."""
    return text.replace("\u2060", "").replace("\u00a0", " ")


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
        self.assertEqual(meter("Hermes", [dict(native, timestamp=TS, model="gpt-5.4")])[0][3:],
                         [4, {"model": "GPT-5.4"}])
        priced = dict(usage=dict(native["usage"], cost=dict(total=0.5)))
        self.assertEqual(meter("Hermes", [dict(priced, timestamp=TS)])[0][-1], {"loggedNano": 500000000})
        for rt, event in data.items():
            with self.subTest(rt=rt):
                row = dict(timestamp=TS, role="assistant", model="openai/gpt-5.4")
                row.update(event)
                result = meter(rt, [row])
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0][-1], {"usdNano": 22500, "model": "GPT-5.4"})
        for rt, event in (("Cline", dict(api, modelInfo=dict(modelId="gpt-5.4", providerId="openai"))),
                          ("Cline", dict(id="r", role="assistant", metrics=dict(inputTokens=3, outputTokens=1),
                                         modelInfo=dict(id="openai/gpt-5.4"))),
                          ("CodeBuddy", dict(chat, type="function_call", providerData=dict(requestModelId="gpt-5.4-pay")))):
            with self.subTest(rt=rt, event=event):
                self.assertEqual(meter(rt, [dict(event, timestamp=TS)])[0][-1]["model"], "GPT-5.4")

    def test_public_model_names(self):
        """Spellings of one model share a name. Whatever is not public stays out."""
        for name in pricing.RATES:
            self.assertIn(pricing.title(name), pricing.TITLES)
            self.assertEqual(pricing.title(pricing.title(name)), pricing.title(name))
        for title, names in {
            "GPT-5.4": ("gpt-5.4", "openai/gpt-5.4", "GPT-5.4", "gpt-5.4-xhigh", "gpt-5.4-high-fast", "gpt-5.4-2026-03-05"),
            "GPT-5.3 Codex Spark": ("gpt-5.3-codex-spark",),
            "GPT-5.1 Codex Max": ("gpt-5.1-codex-max", "gpt-5.1-codex-max-high"),
            "GPT-4o": ("gpt-4o", "gpt-4o-2024-08-06"),
            "o3": ("o3", "o3-2025-04-16"),
            "Claude Sonnet 4.5": ("claude-sonnet-4-5-20250929", "claude-4.5-sonnet-thinking", "claude-sonnet-4-5@20250929",
                                  "us.anthropic.claude-sonnet-4-5-20250929-v1:0", "anthropic/claude-sonnet-4.5", "claude-sonnet-4-5[1m]"),
            "Claude Sonnet 4": ("claude-sonnet-4-20250514", "claude-4-sonnet", "claude-sonnet-4-0"),
            "Gemini 3.1 Pro": ("gemini-3.1-pro-preview", "gemini-3.1-pro-preview-customtools", "models/gemini-3.1-pro-high"),
            "Kimi K2.5": ("kimi-k2.5", "k2p5", "moonshotai/Kimi-K2.5"),
            "Kimi K3": ("k3", "k3-256k"),
            "Kimi for Coding": ("kimi-for-coding",),
            "GLM-4.6": ("glm-4.6", "z-ai/glm-4.6:exacto", "glm-4p6"),
            "DeepSeek V3.2 Exp": ("deepseek/deepseek-v3.2-exp",),
            "MiniMax M2.5": ("MiniMax-M2.5", "minimax-m2.5-free"),
            "Hy4": ("hy4", "hy4-preview"),
            "Composer 2": ("composer-2-fast",),
            # An unknown word can be the name of a customer or a project. Only the brand is safe.
            "GPT": ("gpt-5.4-acme",),
            "Claude": ("claude-acme-4-5",),
            "": ("my-gpt-5.4", "ft:gpt-5.4:acme::x1", "acme/secret", "default", "auto", "<synthetic>", "", " ", None, 5, "gpt-5.4" * 99),
        }.items():
            for name in names:
                with self.subTest(name=name):
                    self.assertEqual(pricing.title(name), title)

    def test_duplicate_and_missing_cache(self):
        u = dict(input_tokens=100, output_tokens=10)
        a = dict(type="event_msg", timestamp=TS, payload=dict(type="token_count", info=dict(last_token_usage=u)))
        b = dict(type="token_usage_record", timestamp=TS, payload=dict(model="gpt-5.4", response_id="r",
                 usage=dict(u, cached_input_tokens=90)))
        for pair in ((a, b), (b, a)):
            rows = meter("Codex", pair)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][-1], {"usdNano": 197500, "model": "GPT-5.4"})
        self.assertEqual(pricing.estimate("Codex", {}, 110, "gpt-5.4", u), (0, "GPT-5.4"))
        self.assertEqual(pricing.estimate("Cursor", dict(model="gpt-5", tokenUsage=dict(inputTokens=110)), 110), (0, "GPT-5"))

    def test_token_copy_uses_recorded_facts(self):
        data = dict(agents={"Codex": 10000}, models={"GPT-5.4": 6000, "Kimi K3": 4000}, peakDay="2025-07-12",
                    peak=3500, total=10000, pricedTokens=9190, usdNano=256830000000)
        page = render.token_page(data)
        self.assertIn("真省", page["title"])
        self.assertIn("这么多 Token", render.token_page(dict(data, total=10**6))["title"])
        self.assertIn("7 月 12 日最上头，一天就烧掉 3.50K Token。", plain(page["body"]))
        self.assertIn("GPT-\u20605.4", page["body"])
        self.assertTrue(page["tokenValue"].startswith("价值约 ¥"))
        self.assertIn("91.9%", page["tokenNote"])
        self.assertNotIn("quote", page)
        single = render.token_page(dict(data, models={"GPT-5.4": 10000}, peak=10000, pricedTokens=0))
        self.assertIn("留下了用量记录", single["title"])
        for part in ("100%", "价值", "最上头"):
            self.assertNotIn(part, single["body"])
        imported = render.token_page(dict(data, source="tokscale"))
        self.assertIn("Tokscale", imported["tokenNote"])

    def test_models_compete_for_the_podium(self):
        other, by_agent = usage.OTHER, "没认出主力模型，改按助手排名。"
        for models, agents, ranking, note in (
                ({"GLM-4.7": 80, "GPT-5.4": 600, "o3": 1, "Kimi K3": 319}, {},
                 "4 个模型轮番上场，冠军 GPT-5.4 拿下 60%，亚军 Kimi K3 占 31.9%，季军 GLM-4.7 占 8%。", ""),
                ({"Kimi K3": 500, "GPT-5.4": 500}, {}, "2 个模型轮番上场，冠军 GPT-5.4 拿下 50%，亚军 Kimi K3 占 50%。", ""),
                ({"GPT-5.4": 99999, "Kimi K3": 1}, {}, "2 个模型轮番上场，冠军 GPT-5.4 拿下 99.9% 以上，亚军 Kimi K3 占不到 0.1%。", ""),
                ({"GPT-5.4": 1000}, {}, "全年由 GPT-5.4 一个模型包场。", ""),
                ({"GPT-5.4": 877, other: 123}, {}, "GPT-5.4 一个模型就拿下 87.7%。", "另有 12.3% 的用量认不出模型，没参加排名。"),
                ({"GPT-5.4": 995, other: 5}, {}, "GPT-5.4 一个模型就拿下 99.5%。", ""),
                # The unnamed calls could all belong to one model that did more.
                ({"GPT-5.4": 400, "Kimi K3": 200, other: 400}, {"Codex": 700, "其他助手": 300},
                 "Codex 一个助手就拿下 70%。", by_agent + "另有 30% 的用量认不出助手，没参加排名。"),
                (None, {"WorkBuddy": 600, "Codex": 400}, "2 个助手轮番上场，冠军 WorkBuddy 拿下 60%，亚军 Codex 占 40%。", by_agent),
                (None, {"WorkBuddy": 1000}, "全年由 WorkBuddy 一个助手包场。", by_agent),
                (None, {"其他助手": 1000}, "用量都来自其他助手。", "")):
            with self.subTest(ranking=ranking):
                page = render.token_page(dict(total=sum((models or agents).values()), peak=9, peakDay="2025-07-12", agents=agents,
                                              **(dict(models=models) if models else {})))
                self.assertEqual(plain(page["body"]), ranking + "7 月 12 日最上头，一天就烧掉 9 Token。")
                self.assertEqual(page["tokenNote"], "这里只算有记录的用量，也算上了缓存。" + note)

    def test_logged_fallback_and_currency(self):
        row = dict(timestamp=TS, role="assistant", cost=1, tokens=dict(input=3, output=1))
        direct = meter("OpenCode", [dict(row, modelID="gpt-5.4")])
        self.assertEqual(direct[0][-1], {"usdNano": 22500, "model": "GPT-5.4"})
        stats = usage.aggregate(meter("OpenCode", [row]), 2025, timezone.utc)
        page = render.token_page(usage.public(stats, 2025))
        self.assertIn("含工具记录金额", page["tokenNote"])
        self.assertIn("价值约 ¥", page["body"])
        self.assertIn("/ $1.00", page["body"])
        self.assertNotIn("tokenValue", render.token_page(dict(stats, pricedTokens=1)))
        self.assertIn("部分用量", render.token_page(dict(stats, pricedTokens=2))["body"])
