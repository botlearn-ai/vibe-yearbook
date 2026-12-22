"""Persona axes, record cards and their rendering, on synthetic histories only."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import persona
import render


def history(days=30, per_session=5, text="继续", runtime="cc", project="p1"):
    rows = []
    for d in range(days):
        for i in range(per_session):
            rows.append(dict(ts=f"2025-03-{1 + d % 28:02}T{9 + d // 28:02}:{i:02}:00+08:00",
                             runtime=runtime, session=f"s{d}", device="", project=project, text=text))
    return rows


class PersonaTests(unittest.TestCase):
    def run_analyze(self, rows):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        with (root / "e.jsonl").open("w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        subprocess.run([sys.executable, "-B", str(ROOT / "scripts/analyze.py"), "--year", "2025",
                        "--tz=+08:00", "--out", str(root / "out"), str(root / "e.jsonl")],
                       check=True, capture_output=True)
        return json.loads((root / "out/persona.json").read_text(encoding="utf-8"))

    def test_discoveries_count_openers_and_followups_in_the_same_session(self):
        rows = history(days=3, per_session=2, text="收尾了")
        for i, minute in enumerate((1, 10, 11)):
            rows[i*2+1].update(text="换一个问题", ts=f"2025-03-0{i+1}T09:{minute:02}:00+08:00")
        # An unrelated message in another session must not count as a reply.
        rows.append(dict(rows[4], session="other", ts="2025-03-03T09:01:00+08:00", text="另一件事"))
        leads = self.run_analyze(rows + [rows[0]])["discoveries"]
        by_kind = {x["kind"]: x for x in leads}
        self.assertEqual(by_kind["opener"]["messages"], 3)
        self.assertEqual(by_kind["followup"]["followedWithin10m"], 2)
        self.assertEqual(by_kind["followup"]["examples"], [["F1:L1","F1:L2"],["F1:L3","F1:L4"]])
        self.assertNotIn("收尾了", json.dumps(leads, ensure_ascii=False))

    def test_closing_clauses_need_varied_messages_and_never_export_text(self):
        rows = history(days=4, per_session=1, text="先把图改一下，等我点头。")
        self.assertFalse(any(x["kind"] == "ending" for x in self.run_analyze(rows)["discoveries"]))
        for i, row in enumerate(rows):
            row["text"] = f"本周的设计稿版本{i}，等我点头。"
        leads = self.run_analyze(rows)["discoveries"]
        ending = next(x for x in leads if x["kind"] == "ending")
        self.assertEqual((ending["days"], ending["messages"]), (4, 4))
        self.assertNotIn("等我点头", json.dumps(leads, ensure_ascii=False))

    def test_thanks_messages_and_occurrences_are_different(self):
        data = self.run_analyze(history(days=2, per_session=1, text="谢谢，辛苦了"))
        thanks = next(x for x in data["records"] if x["key"] == "thanks")
        self.assertEqual((thanks["value"], thanks["messages"]), (4, 2))

    def test_size_counts_chinese_characters_and_english_words(self):
        self.assertEqual(persona.size("把书号当文本 keep leading zeros"), 9)
        self.assertTrue(persona.GO.match("继续。"))
        self.assertTrue(persona.GO.match("go on"))
        self.assertFalse(persona.GO.match("继续把按钮改成绿色"))

    def test_small_history_gets_no_persona(self):
        out = self.run_analyze(history(days=5))
        self.assertIn("skipped", out["persona"])
        self.assertTrue(out["records"])

    def test_short_go_ahead_single_assistant_one_project(self):
        out = self.run_analyze(history())
        p = out["persona"]
        self.assertEqual(p["code"][:3], "JTF")
        self.assertTrue(p["axes"][2]["why"]["only"])
        self.assertEqual(p["code"], "JTFD")
        self.assertEqual(p["name"], "默契搭档")
        # Refs only, never message text.
        self.assertNotIn("继续", json.dumps(out, ensure_ascii=False).replace("「继续」", ""))

    def test_long_checked_specs_across_assistants(self):
        spec = "先跑一遍测试再截图给我验收。" + "要求写全" * 60
        rows = history(text=spec, runtime="cc") + history(text=spec, runtime="codex", project="p2")
        for i, row in enumerate(rows[1::2]):
            row["session"] = "x" + row["session"]
        p = self.run_analyze(rows)["persona"]
        self.assertEqual(p["code"][:3], "BCO")
        self.assertIn(p["code"], persona.TYPES)

    def test_unassigned_projects_leave_the_axis_undecided(self):
        p = self.run_analyze(history(project=""))["persona"]
        self.assertEqual(p["code"][3], "-")
        self.assertNotIn("name", p)
        self.assertIn("missing", p["axes"][3]["why"])

    def test_every_type_name_is_unique_and_positive(self):
        names = [n for n, _ in persona.TYPES.values()]
        self.assertEqual(len(persona.TYPES), 16)
        self.assertEqual(len(set(names)), 16)
        banned = ("缺乏", "不够", "依赖", "拖延", "焦虑", "控制", "混乱", "崩溃", "懒")
        for name, line in persona.TYPES.values():
            self.assertFalse(any(w in name + line for w in banned), name)


class PersonaRenderTests(unittest.TestCase):
    def setUp(self):
        examples = ROOT / "examples"
        self.stats = render.validate_stats(json.loads((examples / "persona-stats.json").read_text(encoding="utf-8")))
        self.draft = json.loads((examples / "persona-story.json").read_text(encoding="utf-8"))

    def test_sample_renders_persona_and_records(self):
        story = render.validate_story(copy.deepcopy(self.draft), self.stats["year"])
        self.assertEqual(story["chapters"][-1]["persona"]["code"], "JTOD")
        self.assertEqual(story["chapters"][0]["items"][0]["value"], "00:12")
        self.assertNotIn("quiz", json.dumps(story, ensure_ascii=False))
        for theme in ("show", "fieldnotes"):
            html = render.assemble(render.select_template(dict(story), theme), self.stats, story)
            self.assertNotIn("__YEARBOOK_", html)

    def test_invalid_persona_and_records_are_refused(self):
        bad = copy.deepcopy(self.draft)
        bad["chapters"][-1]["persona"]["code"] = "XYZW"
        with self.assertRaises(ValueError):
            render.validate_story(bad, self.stats["year"])
        bad = copy.deepcopy(self.draft)
        del bad["chapters"][0]["items"][0]["value"]
        with self.assertRaises(ValueError):
            render.validate_story(bad, self.stats["year"])
        bad = copy.deepcopy(self.draft)
        bad["chapters"][-1]["items"].pop()
        with self.assertRaises(ValueError):
            render.validate_story(bad, self.stats["year"])


class CleanupAndTraitTests(unittest.TestCase):
    def test_app_wrappers_and_automation_are_not_typing(self):
        import collect
        keep = lambda t: collect.clean({"text": t}, "Codex")
        self.assertEqual(keep("# In app browser:\n- Current URL: x\n\n## My request for Codex:\n先回退这次修改"), "先回退这次修改")
        self.assertEqual(keep("# Files mentioned by the user:\n\n## a.png: /tmp/a.png\n\n## My request:\n换个风格\n<image name=x></image>"), "换个风格")
        for machine in ("<heartbeat>\n<automation_id>x</automation_id>\n</heartbeat>",
                        "<side-sessions-event>None of the sessions</side-sessions-event>",
                        "Background (from the session that started this one):\n交接",
                        "I hit my usage limit while you were working, but it has reset now.",
                        "Try again", "# AGENTS.md instructions <INSTRUCTIONS> x"):
            self.assertEqual(keep(machine), "", machine)
        self.assertTrue(collect.automated({"source": "exec"}))
        self.assertFalse(collect.automated({"source": "vscode"}))

    def test_traits_only_show_above_the_line(self):
        rows = history(text="谢谢，继续")
        out = PersonaTests.run_analyze(PersonaTests(), rows)
        keys = [t["key"] for t in out["traits"]]
        self.assertIn("thanks", keys)
        self.assertIn("terse", keys)
        self.assertNotIn("night", keys)

    def test_agents_compare_only_with_two_real_assistants(self):
        one = PersonaTests.run_analyze(PersonaTests(), history())
        self.assertEqual(one["agents"], [])
        rows = history(runtime="cc") + history(runtime="codex", project="p2")
        for row in rows[150:]:
            row["session"] = "x" + row["session"]
        two = PersonaTests.run_analyze(PersonaTests(), rows)["agents"]
        self.assertEqual({a["name"] for a in two["agents"]}, {"Claude Code", "Codex"})
        self.assertEqual(two["sharedDays"], two["activeDays"])
        self.assertTrue(all(a["topProjects"] for a in two["agents"]))

    def test_agents_report_what_each_one_is_used_for(self):
        rows = history(runtime="cc", text="提交并开 PR") + history(runtime="codex", project="p2", text="读一下这份文档")
        for row in rows[150:]:
            row["session"] = "x" + row["session"]
        cc, codex = PersonaTests.run_analyze(PersonaTests(), rows)["agents"]["agents"]
        self.assertEqual([s["key"] for s in cc["standout"]], ["pr"])
        self.assertEqual([s["key"] for s in codex["standout"]], ["doc"])
        self.assertEqual(cc["standout"][0]["ofAll"], 1.0)
        self.assertEqual(cc["standout"][0]["messages"], 150)

    def test_agents_standout_needs_a_clear_gap(self):
        rows = history(runtime="cc", text="看下预览") + history(runtime="codex", project="p2", text="看下预览")
        for row in rows[150:]:
            row["session"] = "x" + row["session"]
        for agent in PersonaTests.run_analyze(PersonaTests(), rows)["agents"]["agents"]:
            self.assertEqual(agent["standout"], [])

    def test_stat_page_needs_one_value(self):
        story = {"title": "t", "subtitle": "s", "scope": "s", "closing": "c", "takeaway": "t",
                 "chapters": [{"title": "t", "body": "b", "art": "stat",
                               "items": [{"name": "最长连续", "value": "21 天", "detail": "d"}],
                               "evidence": [{"date": "2025-03-01", "fact": "f"}]}]}
        self.assertEqual(render.validate_story(copy.deepcopy(story), 2025)["chapters"][0]["items"][0]["value"], "21 天")
        story["chapters"][0]["items"].append({"name": "x", "value": "1", "detail": "d"})
        with self.assertRaises(ValueError):
            render.validate_story(story, 2025)


if __name__ == "__main__":
    unittest.main()
