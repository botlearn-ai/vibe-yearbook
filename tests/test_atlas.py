"""Offline Atlas template smoke tests using only public fixtures."""
import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import render
from find_work import candidates


class AtlasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        samples = render.ASSETS.parent / "examples"
        cls.stats = render.validate_stats(json.loads((samples / "persona-stats.json").read_text()))
        cls.raw = json.loads((samples / "persona-story.json").read_text())

    def test_bundled_template(self):
        story = render.validate_story(self.raw, self.stats["year"])
        html = render.assemble(render.select_template(story), self.stats, story)
        for marker in ("__ART_", "__ATLAS_", "__YEARBOOK_"):
            self.assertNotIn(marker, html)
        self.assertIn("data:image/webp;base64,", html)
        mark = (render.ASSETS / "atlas/botlearn.png").read_bytes()
        self.assertEqual(html.count(base64.b64encode(mark).decode("ascii")), 1)
        self.assertIn("const firstWork=''", html)
        self.assertIn('role="progressbar"', html)
        self.assertIn("function drawPrint", html)
        self.assertIn("bindPaperFeed", html)
        self.assertNotIn("滚动查看完整单据", html)
        self.assertIn("重新出纸", html)
        self.assertIn("保存分享海报", html)
        self.assertIn("复制图片", html)
        self.assertIn("保存图片", html)
        self.assertIn("paper-feed", html)
        self.assertIn("年度小票", html)
        self.assertNotIn("生成长图", html)
        self.assertNotIn("重新选择", html)
        self.assertNotIn("showChoices", html)
        self.assertNotIn('class="award"', html)
        self.assertNotIn('"art":"persona"', html)
        self.assertNotIn(self.raw["chapters"][-1]["section"], html)
        self.assertNotIn("share-tabs", html)
        self.assertIn("<h1>AI 年度回忆录</h1>", html)
        self.assertNotIn("Vibe Coding 年度总结", html)
        self.assertNotIn("AI 使用年鉴", html)
        self.assertIn("const posterTitle='AI 年度回忆录'", html)
        self.assertEqual(html.count("type(posterTitle,"), 2)
        self.assertIn("s.year+' '+posterTitle", html)
        self.assertNotIn("称号海报", html)
        self.assertEqual(html.count("function drawCourseQR("), 1)
        for key in ("auto", "menu", "stats", "poster"):
            self.assertNotIn(f'id="{key}"', html)
        self.assertEqual(html.count('id="mute"'), 1)
        for marker in ('<footer', 'id="wave"', 'id="play"', 'id="next"', 'id="track"'):
            self.assertNotIn(marker, html)

    def test_scene_selection_and_single_copy(self):
        story = render.validate_story(self.raw, self.stats["year"])
        template = render.select_template(story, "atlas")
        chapters = story["chapters"]
        self.assertEqual(render.atlas_scene(chapters[0], 0, None), "launch")
        self.assertEqual(render.atlas_scene(chapters[0], 0, True), "work")
        self.assertEqual(render.atlas_scene(dict(chapters[0], art="agents"), 1, None), "agents")

        for label, scene in (("最长连续", "calendar"), ("灵感时段", "clock"), ("最投入的一天", "daily"),
                             ("死磕指数", "revise"), ("礼貌指数", "thanks"), ("陪你最久的项目", "project")):
            chapter = dict(chapters[0], section=label, items=[])
            self.assertEqual(render.atlas_scene(chapter, 1, None), scene)
        calendar = next(c for c in chapters if c["section"] == "连续使用 AI 最久")
        html = render.assemble(template, self.stats, dict(story, chapters=[calendar, calendar]))
        for key in render.ATLAS_PROPS:
            data = (render.ASSETS / "atlas" / (key + ".webp")).read_bytes()
            self.assertEqual(html.count(base64.b64encode(data).decode()), int(key == "calendar"))
        self.assertNotIn("scene", calendar)

    def test_editorial_labels_keep_their_illustrations(self):
        story = render.validate_story(self.raw, self.stats["year"])
        scenes = [render.atlas_scene(c, i, None) for i, c in enumerate(render.atlas_content(story))]
        self.assertEqual(scenes, ["launch", "talk", "project", "calendar", "clock", "thanks", "phrase", "revise"])
        self.assertEqual(story["chapters"][5]["headline"], "谢谢")
        self.assertEqual(story["chapters"][6]["headline"], "继续")

    def test_backdrops_follow_the_story(self):
        story = render.validate_story(self.raw, self.stats["year"])
        template = render.select_template(story, "atlas")
        first = story["chapters"][0]
        phrase = next(c for c in story["chapters"] if c["section"] == "你说得最多的话")
        html = render.assemble(template, self.stats, dict(story, chapters=[phrase, first, phrase]))
        for key in ("sky", "voice", "finale"):
            data = (render.ASSETS / "atlas" / (key + ".webp")).read_bytes()
            self.assertEqual(html.count(base64.b64encode(data).decode()), int(key != "finale"))
        self.assertNotIn("backdrop", phrase)
        custom = dict(first, section="自定义", items=[], title="我的作品")
        for index in range(4):
            self.assertEqual(render.atlas_scene(custom, index, None), "first")

    def test_atlas_editorial_scenes(self):
        samples = render.ASSETS.parent / "examples"
        stats = render.validate_stats(json.loads((samples / "show-stats.json").read_text()))
        raw = json.loads((samples / "show.json").read_text())
        story = render.validate_story(raw, stats["year"])
        template = render.select_template(story, "atlas")
        html = render.assemble(template, stats, story)
        for art in ("growth", "promises", "epithet"):
            self.assertIn('"scene":"' + art + '"', html)
        for key in ("slate", "thanks", "board-book", "board-note"):
            data = (render.ASSETS / "atlas" / (key + ".webp")).read_bytes()
            self.assertEqual(html.count(base64.b64encode(data).decode()), 1)
        for art in ("stat", "records"):
            self.assertEqual(render.atlas_scene(dict(art=art, section="Codex"), 1, None), "assistant")
            favourite = dict(art=art, section="年度爱用 Agent", items=[{"name": "Kimi CLI", "value": "Kimi CLI"}])
            self.assertEqual(render.atlas_scene(favourite, 1, None), "assistant")

    def test_blank_boards_are_shared_and_only_embedded_when_needed(self):
        story = render.validate_story(self.raw, self.stats["year"])
        chapter = story["chapters"][0]
        chapters = [dict(chapter, art="agents")] + [
            dict(chapter, art="stat", section=tool) for tool in ("Claude Code", "Codex")]
        html = render.assemble(render.select_template(story, "atlas"), self.stats, dict(story, chapters=chapters))
        for name in ("clip", "stats", "book", "note"):
            data = (render.ASSETS / "atlas" / ("board-" + name + ".webp")).read_bytes()
            self.assertEqual(html.count(base64.b64encode(data).decode()), int(name in ("clip", "stats")))

    def test_timed_notes_share_art_with_plans(self):
        timed = dict(art="records", section="调整", title="改完再看", items=[{"name": "00:11"}, {"name": "00:15"}])
        self.assertEqual(render.atlas_scene(timed, 2, None), "moments")
        timed["items"][1]["name"] = "25:61"
        self.assertNotEqual(render.atlas_scene(timed, 2, None), "moments")
        html = render.atlas_template("__ATLAS_PROPS__", None, {"promises", "moments"})
        art = (render.ASSETS / "atlas/board-note.webp").read_bytes()
        self.assertEqual(html.count(base64.b64encode(art).decode()), 1)

    def test_work_opens_without_a_navigation_tutorial(self):
        story = render.validate_story(self.raw, self.stats["year"])
        first = dict(story["chapters"][0], section="今年第一个项目",
                     quote="我希望每一页下一页按钮的位置尽可能保持一致")
        story["chapters"] = [first]
        self.assertEqual(render.atlas_content(story), [first])
        self.assertEqual(render.atlas_scene(first, 0, True), "work")
        for change in (dict(section="翻页之前"), dict(title="试试把鼠标停在「下一页」")):
            story["chapters"] = [dict(first, **change), first]
            with self.assertRaisesRegex(ValueError, "阅读引导"):
                render.assemble(render.select_template(story, "atlas"), self.stats, story,
                                first_work=Path("not-read.png"))

    def test_find_work_only_lists_plausible_local_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("art/work.png", "art/random.png", "game.html", ".cache/game.png",
                         "node_modules/game.png", "art/.game.png"):
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.touch()
            (root / "game.png").symlink_to(root / "art/work.png")
            (root / "linked").symlink_to(root / ".cache", target_is_directory=True)
            self.assertEqual(candidates([root], ["Game"]), [root / "game.html", root / "art/work.png"])

    def test_first_work_is_opt_in(self):
        story = render.validate_story(self.raw, self.stats["year"])
        template = render.select_template(story, "atlas")
        with tempfile.TemporaryDirectory() as d:
            png = Path(d) / "private-name.png"
            png.write_bytes(b"<svg></svg>")
            with self.assertRaises(ValueError):
                render.assemble(template, self.stats, story, first_work=png)
            data = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO9WnWQAAAAASUVORK5CYII=")
            png.write_bytes(data)
            html = render.assemble(template, self.stats, story, first_work=png)
            self.assertNotIn(png.name, html)
            self.assertIn("const firstWork='data:image/png;base64,", html)
            with self.assertRaises(ValueError):
                render.assemble(render.select_template(story, "show"), self.stats, story, first_work=png)

    def test_result_bookmark_is_scoped_to_the_report(self):
        story = render.validate_story(self.raw, self.stats["year"])
        path = render.select_template(story, "atlas")

        def bookmark(data):
            html = render.assemble(path, self.stats, data)
            return html.split("botlearn:yearbook:seen:", 1)[1].split("'", 1)[0]

        key = bookmark(story)
        self.assertRegex(key, r"^[0-9a-f]{24}$")
        self.assertEqual(key, bookmark(story))
        self.assertNotEqual(key, bookmark(dict(story, title="另一份报告")))

    def test_display_name_uses_public_field_checks(self):
        for name in ("long" * 6, "/Users/private", "contact@example.com"):
            with self.assertRaises(ValueError):
                render.validate_story(dict(self.raw, displayName=name), self.stats["year"])

    def test_print_portrait_follows_title_only(self):
        root = render.ASSETS / "atlas"
        story = render.validate_story(self.raw, self.stats["year"])
        template = render.select_template(story, "atlas")
        # An old personality card alone should never trigger a title portrait.
        plain = render.assemble(template, self.stats, story)
        self.assertNotIn('"portrait":', plain)
        title = dict(zh="接力导演", en="The Relay Director", why="搭入口的同时安排片头拍摄。")
        html = render.assemble(template, self.stats, dict(story, epithet=title))
        self.assertEqual(render.atlas_portrait(title), "portraits/director")
        self.assertEqual(render.atlas_portrait(dict(title, zh="接力手")), "portraits/director")
        self.assertEqual(render.atlas_portrait(dict(title, zh="接力手", en="Relay Runner")), "finale")
        for _, name in render.TITLE_PORTRAITS:
            data = (root / "portraits" / (name + ".webp")).read_bytes()
            self.assertEqual(html.count(base64.b64encode(data).decode()), int(name == "director"))

    def test_poster_line(self):
        line = "这一年，我在街角开了一家书摊。"
        story = render.validate_story(dict(self.raw, posterLine=line), self.stats["year"])
        self.assertEqual(story["posterLine"], line)
        for text in ["字"*27, "test@example.com", "/Users/private"]:
            with self.assertRaises(ValueError):
                render.validate_story(dict(self.raw, posterLine=text), self.stats["year"])

    def test_headline_keeps_the_underlying_value(self):
        chapter = dict(self.raw["chapters"][0], headline="你先理解一下")
        def parse(text):
            raw = dict(self.raw, chapters=[dict(chapter, headline=text)])
            return render.validate_story(raw, self.stats["year"])["chapters"][0]
        item = parse(chapter["headline"])
        self.assertEqual(item["headline"], chapter["headline"])
        self.assertEqual(item["items"][0]["value"], "00:12")
        for text in ("", None, "测"*17, "a@example.com", "两\n行"):
            with self.assertRaises(ValueError):
                parse(text)

    def test_receipt_has_tool_symbols_without_an_agent_page(self):
        tools = render.atlas_template("__ATLAS_TOOLS__", None, {"calendar"})
        self.assertIn('id="tool-claudecode"', tools)
        self.assertIn('id="tool-codex"', tools)

    def test_receipt_counts_require_reviewed_integer_fields(self):
        def project(counts, **flags):
            chapter = dict(self.raw["chapters"][0], shareCounts=counts, **flags)
            return render.validate_story(dict(self.raw, chapters=[chapter]), self.stats["year"])["chapters"][0]
        counts = {"checkIn": 4, "spacing": 12, "multiToolDays": 3}
        self.assertEqual(project(counts, shareDefault=True)["shareCounts"], counts)
        for flags in ({}, {"shareDefault": False}):
            with self.assertRaises(ValueError):
                project(counts, **flags)
        for invalid in ([], {}, {"unknown": 3}, {"spacing": True}, {"spacing": "raw quote"},
                        {"checkIn": 0}, {"multiToolDays": 367}, {"spacing": -1}):
            with self.assertRaises(ValueError):
                project(invalid, shareDefault=True)

    def test_share_projection(self):
        chapter = dict(self.raw["chapters"][0], shareText="这一天我做了点什么。", shareDefault=True)
        raw = dict(self.raw, chapters=[chapter])
        item = render.validate_story(raw, self.stats["year"])["chapters"][0]
        self.assertEqual(item["shareText"], chapter["shareText"])
        self.assertTrue(item["shareDefault"])
        for props in (dict(shareDefault="true"), dict(shareText="a@example.com"), dict(shareText="测"*73)):
            with self.assertRaises(ValueError):
                render.validate_story(dict(raw, chapters=[dict(chapter, **props)]), self.stats["year"])

    def test_private_key_like_text(self):
        with self.assertRaises(ValueError):
            render.validate_story(dict(self.raw, subtitle="AIza" + "x" * 35), self.stats["year"])

class AtlasLayoutTests(unittest.TestCase):
    def test_epithet_headings_preserve_prose(self):
        name = "边界巡查员"
        page = dict(art="epithet", section="年度称号", title="你总要再看一眼画面外面", body="继续追问")
        for title, headline, expected in [
            (page["title"], None, name), (page["title"], name, name),
            (page["title"], page["title"], name), ("我是"+name, name, None),
            (name, None, None), (page["title"], "再看一眼", "再看一眼"),
        ]:
            source = dict(page, title=title)
            if headline:
                source["headline"] = headline
            story = dict(epithet=dict(zh=name), chapters=[source])
            result, = render.atlas_content(story)
            self.assertEqual(result.get("headline"), expected)
            self.assertEqual(result["title"], title)
            self.assertEqual(source.get("headline"), headline)
            self.assertEqual(render.atlas_content(dict(story, chapters=[result])), [result])

    def test_page_specific_guidance(self):
        page = dict(art="agents", items=[{}, {}], title="对比", body="助手")
        self.assertEqual(list(render.atlas_warnings([page])), [])
        pages = [dict(page, art="custom"), dict(page, art="growth", title="长"*24),
                 dict(page, art="epithet", headline="称号")]
        notes = list(render.atlas_warnings(pages))
        for message in ("第 1 章 art", "第 2 章文字", "第 2 章 growth", "第 3 章称号"):
            self.assertTrue(any(message in line for line in notes))

    def test_invalid_page_identifies_chapter_and_field(self):
        raw = json.loads((render.ASSETS.parent / "examples/persona-story.json").read_text())
        page = raw["chapters"][1]
        for key in ("title", "body", "evidence", "growth", "quiz", "promises", "persona"):
            bad = page.copy()
            if key in bad:
                del bad[key]
            else:
                bad[key] = []
            with self.assertRaisesRegex(ValueError, f"第 2 章.*{key}"):
                render.validate_story(dict(raw, chapters=[raw["chapters"][0], bad]), 2026)

    def test_copy_budget(self):
        def issues(body, quote):
            return list(render.atlas_copy_issues([dict(body="字"*body, quote="句"*quote)]))
        self.assertFalse(issues(70, 15))
        self.assertFalse(issues(53, 32))
        for size in [(70, 16), (71, 0), (10, 33)]:
            self.assertIn("第 1 章", issues(*size)[0])
