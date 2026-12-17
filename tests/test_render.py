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
        self.assertEqual(render.select_template(book).name, "fieldnotes.html")
        self.chapter["part"] = 5
        self.story["theme"] = "album"
        book = render.validate_story(self.story, 2026)
        self.assertEqual(render.select_template(book).name, "album.html")
        self.assertEqual(render.select_template(book, "fieldnotes").name, "fieldnotes.html")
        self.assertEqual(book["theme"], "fieldnotes")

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
