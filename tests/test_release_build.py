"""Public download artifacts must reproduce, stay offline and exclude unrelated files."""
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_release as release
sys.path.pop(0)

REV = "1a" * 20


class ReleaseBuildTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"

    def test_reproducible_public_projection(self):
        source = self.root / "sample"
        for name, data in release.inputs(release.ROOT, REV).items():
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        shutil.copyfile(release.ROOT / "SKILL.md", source / "SKILL.md")
        for name in (".env", "examples/private.jsonl", "scripts/draft.py", "references/local.md"):
            (source / name).write_text("sensitive sample", encoding="utf-8")

        other = self.root / "other"
        release.build(source, REV, other)
        release.build(release.ROOT, REV, self.out)
        sums = (self.out / "SHA256SUMS").read_text(encoding="utf-8")
        self.assertEqual(sums, (other / "SHA256SUMS").read_text(encoding="utf-8"))
        self.assertEqual(sums, "".join(
            f"{sha256(p.read_bytes()).hexdigest()}  {p.relative_to(self.out).as_posix()}\n"
            for p in sorted(self.out.rglob("*"))
            if p.is_file() and p.name != "SHA256SUMS"
        ))

        skill = (self.out / "SKILL.md").read_text(encoding="utf-8")
        archive = self.out / release.ZIP
        self.assertIn(sha256(archive.read_bytes()).hexdigest(), skill)
        prefix = f"{release.BASE}releases/{REV}/"
        self.assertIn(prefix + release.ZIP, skill)
        for link in re.findall(r"\]\((https://[^)#]+)", skill):
            self.assertTrue(link.startswith(prefix), link)
            self.assertTrue((self.out / link[len(prefix):]).is_file(), link)
        with ZipFile(archive) as z:
            version = sha256(z.read("vibe-yearbook/SHA256SUMS")).hexdigest()[:16]
            self.assertIn(version, skill)
            self.assertIn(version.encode(), z.read("vibe-yearbook/SKILL.md"))
            self.assertIsNone(z.testzip())
            self.assertTrue(all(n.startswith("vibe-yearbook/") for n in z.namelist()))
            self.assertIn(prefix.encode(), z.read("vibe-yearbook/SKILL.md"))
            for line in z.read("vibe-yearbook/SHA256SUMS").decode().splitlines():
                digest, name = line.split("  ")
                self.assertEqual(sha256(z.read("vibe-yearbook/" + name)).hexdigest(), digest)
        html = (self.out / "demo.html").read_text(encoding="utf-8")
        data = html.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0]
        stats, story = json.loads(data)
        self.assertEqual(stats["year"], 2026)
        self.assertIn("2026", story["title"])
        self.assertIn("2026", story["scope"])
        self.assertIn(f'yearbook-build" content="{version}"', html)
        self.assertIn("保存分享海报", html)
        self.assertNotIn("生成长图", html)
        self.assertIn("connect-src 'none'", html)

        runtime = source / "scripts/render.py"
        runtime.write_text("bad", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "mismatched"):
            release.build(source, REV, self.root / "bad")
        self.assertFalse((self.root / "bad").exists())

    def test_reject_invalid_paths_and_existing_files(self):
        for revision in ("../../unsafe", "B" * 40, "abc123"):
            with self.assertRaises(ValueError):
                release.build(release.ROOT, revision, self.out)
        self.out.mkdir()
        (self.out / "private").touch()
        with self.assertRaises(ValueError):
            release.build(release.ROOT, REV, self.out)
        (self.root / "guide.md").symlink_to(release.ROOT / "SKILL.md")
        with self.assertRaises(ValueError):
            release.read_input(self.root.resolve(), "guide.md")
