"""Offline renderer contracts. Run python3 -m unittest discover -s tests."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import render


TEMPLATE = """<!doctype html>
<html><head><style>.ink {fill:url(#paint)}</style></head>
<body><script type="application/json" id="data">__ALBUM_DATA__</script></body></html>"""


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.stats = dict(year=2026, days=[1]+[0]*364, messages=1, activeDays=1,
                          sessions=1, devices=1, first="2026-01-01", last="2026-01-01",
                          runtimes={"Other": 1}, monthly={"Other": [1]+[0]*11}, raw="removed")
        self.chapter = dict(title="一", body="正文", section="试验", art="paper-plane",
                            evidence=[dict(date="2026-01-01", fact="打开样稿")])
        self.story = dict(title="合成样本", subtitle="样本", closing="结束", scope="一天",
                          takeaway="一件事", demo=True, chapters=[self.chapter], raw="removed")

    def test_defaults_and_legacy(self):
        book = render.validate_story(self.story, 2026)
        self.assertNotIn("part", book["chapters"][0])
        self.assertEqual(render.select_template(book).name, "album.html")
        self.assertEqual(book["theme"], "show")
        self.chapter["part"] = 5
        self.story["theme"] = "album"
        book = render.validate_story(self.story, 2026)
        self.assertEqual(render.select_template(book).name, "album.html")
        self.assertEqual(render.select_template(book, "fieldnotes").name, "fieldnotes.html")
        self.assertEqual(book["theme"], "fieldnotes")

    def test_show_sample_inlines_full_player(self):
        examples = render.ASSETS.parent / "examples"
        stats = render.validate_stats(json.loads((examples / "show-stats.json").read_text(encoding="utf-8")))
        story = render.validate_story(json.loads((examples / "show.json").read_text(encoding="utf-8")), stats["year"])
        html = render.assemble(render.select_template(story), stats, story)
        self.assertNotIn("__YEARBOOK_", html)
        self.assertIn("function createYearbookScore(", html)
        self.assertIn("function replay(", html)
        self.assertTrue(story["demo"])
        self.assertEqual(len(story["chapters"]), 8)
        self.assertEqual(story["chapters"][2]["quiz"]["answer"], 1)
        self.assertEqual(len(story["chapters"][3]["items"]), 2)

    def test_poster_helper_is_bundled_once_per_theme(self):
        for theme in ("show", "album", "fieldnotes"):
            with self.subTest(theme=theme):
                story = render.validate_story(self.story, 2026)
                html = render.assemble(render.select_template(story, theme), self.stats, story)
                self.assertNotIn("__YEARBOOK_", html)
                self.assertEqual(html.count("function drawCourseQR("), 1)
                self.assertEqual(html.count("drawCourseQR("), 2)
                self.assertIn("做一本自己的 AI 使用年鉴", html)
                self.assertIn("ctx.fillText('做一本自己的'", html)
                self.assertIn("const title = 'AI 使用年鉴'", html)
                self.assertNotIn("扫码看 BotLearn 课程", html)

    def test_interactive_projection(self):
        info = dict(name="小样", detail="只有试用", private="hidden")
        quiz = dict(options=["甲", "乙"], answer=1, explain="根据试用记录")
        self.story.update(cover="folio", track="一年", music={"data": "hidden"})
        self.chapter.update(art="quiz", quiz=quiz, mood="quiet", bars=4)
        book = render.validate_story(self.story, 2026)
        self.assertEqual(book["chapters"][0]["quiz"], quiz)
        self.assertNotIn("music", book)
        for update in (dict(quiz=dict(quiz, answer=2)), dict(quiz=dict(quiz, answer=False)),
                       dict(quiz=dict(quiz, options=["甲", "甲"])), dict(quiz=dict(quiz, explain="name@example.com")),
                       dict(art="mix"), dict(bars=1), dict(mood="bad")):
            with self.subTest(update=update), self.assertRaises(ValueError):
                render.validate_story(dict(self.story, chapters=[dict(self.chapter, **update)]), 2026)
        del self.chapter["quiz"]
        self.chapter.update(art="compare", items=[info, info])
        self.assertNotIn("hidden", str(render.validate_story(self.story, 2026)))
        for items in ([info], [info, dict(info, name="name@example.com")]):
            self.chapter["items"] = items
            with self.assertRaises(ValueError):
                render.validate_story(self.story, 2026)

    def test_only_include_music_when_requested(self):
        book = render.validate_story(self.story, 2026)
        with tempfile.TemporaryDirectory() as tmp:
            music = Path(tmp) / "personal.mp3"
            music.write_bytes(b"ID3\x04\0\0\0\0\0\x07private" + (bytes.fromhex("fffb9000") + bytes(413)) * 20)
            html = render.assemble(render.select_template(book), self.stats, book, music)
            self.assertIn('"music":{"data":', html)
            self.assertNotIn("personal.mp3", html)
            self.assertNotIn("music", book)
            with self.assertRaises(ValueError):
                render.assemble(render.select_template(book, "fieldnotes"), self.stats, book, music)

    def test_custom_template_and_safe_projection(self):
        self.chapter.update(part=9, quote="</script><img>&")
        self.story.update(theme="拼贴", tagline="试验")
        book = render.validate_story(self.story, 2026)
        with self.assertRaises(ValueError):
            render.select_template(book)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "local.html"
            path.write_text(TEMPLATE, encoding="utf-8")
            self.assertEqual(render.select_template(book, "album", path), path)
            html = render.render_html(path.read_text(encoding="utf-8"), render.validate_stats(self.stats), book)
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn("removed", html)
        self.assertNotIn("</script><img>", html)
        _, payload = json.loads(html.split('id="data">')[1].split("</script>")[0])
        self.assertEqual(payload["theme"], "拼贴")
        self.assertTrue(payload["demo"])
        self.assertEqual(payload["chapters"][0]["quote"], self.chapter["quote"])

    def test_cli_and_non_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, content in (("stats", self.stats), ("story", self.story)):
                (root / name).write_text(json.dumps(content), encoding="utf-8")
            (root / "custom.html").write_text(TEMPLATE, encoding="utf-8")
            cmd = [sys.executable, "-B", render.__file__, "--story", "story", "--stats", "stats",
                   "--template", "custom.html", "--theme", "album", "--out", "result.html"]
            subprocess.run(cmd, cwd=tmp, check=True, capture_output=True)
            result = root / "result.html"
            self.assertIn('"theme":"custom"', result.read_text(encoding="utf-8"))
            result.write_text("preserve", encoding="utf-8")
            self.assertNotEqual(subprocess.run(cmd, cwd=tmp, capture_output=True).returncode, 0)
            self.assertEqual(result.read_text(encoding="utf-8"), "preserve")

    def test_check_force_and_art_fit(self):
        long = dict(self.chapter, art="compare", quote="短",
                    items=[dict(name="一二三四五六七八九", detail="短"), dict(name="短", detail="长"*33)])
        book = render.validate_story(dict(self.story, chapters=[long]), 2026)
        notes = render.fit_warnings(book)
        self.assertEqual(len(notes), 2)
        self.assertIn("items[0].name 有 9 字", notes[0])
        voice = render.validate_story(dict(self.story, chapters=[dict(self.chapter, quote="话"*41)]), 2026)
        self.assertEqual(len(render.fit_warnings(voice)), 1)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "stats").write_text(json.dumps(self.stats), encoding="utf-8")
            (root / "story").write_text(json.dumps(dict(self.story, chapters=[long])), encoding="utf-8")
            cmd = [sys.executable, "-B", render.__file__, "--story", "story", "--stats", "stats",
                   "--theme", "show", "--out", "result.html"]
            r = subprocess.run(cmd + ["--check"], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("插图只显示前 8 字", r.stderr)
            self.assertFalse((root / "result.html").exists())
            subprocess.run(cmd, cwd=tmp, check=True, capture_output=True)
            (root / "result.html").write_text("old", encoding="utf-8")
            subprocess.run(cmd + ["--force"], cwd=tmp, check=True, capture_output=True)
            self.assertNotEqual((root / "result.html").read_text(encoding="utf-8"), "old")

    def test_reject_remote_and_executable_marker(self):
        for bad in ('<script src="data:text/javascript,x"></script>', '<a href="https://example.org">',
                    '<script>fetch("/log")</script>', '<img src="relative.png">',
                    '<style>p{background:url(https://example.org)}</style>', render.MARKER):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                render.render_html(TEMPLATE + bad, {}, {})
        with self.assertRaises(ValueError):
            render.render_html(TEMPLATE.replace("application/json", "text/javascript"), {}, {})

    def test_reject_private_or_invalid_content(self):
        for key, value in (("section", "person@example.org"), ("art", "../path"),
                           ("part", False), ("evidence", []),
                           ("evidence", [{"date": "2025-01-01", "fact": "错年"}])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                render.validate_story(dict(self.story, chapters=[dict(self.chapter, **{key: value})]), 2026)
        with self.assertRaises(ValueError):
            render.validate_stats(dict(self.stats, activeDays=2))


if __name__ == "__main__":
    unittest.main()
