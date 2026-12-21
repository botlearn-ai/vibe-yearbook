"""Cloud-free tests of the production release and rollback order."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import publish as pub


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.objects = {}
        self.writes = []
        self.bad = None
        self.current = patch.object(pub, "active_revision", return_value=None)
        self.active = self.current.start()
        self.addCleanup(self.current.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("fetch", "upload"):
            mock = patch.object(pub, name, getattr(self, name))
            mock.start()
            self.addCleanup(mock.stop)

    def upload(self, path, key, immutable):
        self.assertEqual(immutable, key.startswith("releases/"))
        self.writes.append(key)
        if not immutable or key not in self.objects:
            self.objects[key] = path.read_bytes()

    def fetch(self, key, expected=None, attempts=3):
        data = self.objects[key] if key != self.bad else b"blocked"
        if expected and pub.digest(data) != expected:
            raise ValueError("bad digest")
        return data

    def sample(self, revision):
        root = self.root / revision
        root.mkdir()
        archive = revision.encode()
        text = f"{pub.BASE}releases/{revision}/vibe-yearbook.zip {pub.digest(archive)}"
        files = {"SKILL.md": text.encode(), "demo.html": b"demo", "vibe-yearbook.zip": archive,
                 "assets/course-qr.js": b"qr", "references/show.md": b"notes"}
        for name, data in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        (root / pub.INDEX).write_text("".join(
            f"{pub.digest(data)}  {name}\n" for name, data in files.items()))
        return root

    def test_publish_rerun_and_rollback(self):
        a, b = "a" * 40, "b" * 40
        source = self.sample(a)
        pub.publish(a, source)
        self.assertEqual(self.writes[-1], "SKILL.md")
        activation = self.objects.copy()
        pub.publish(a, source)
        self.assertEqual(self.objects, activation)
        pub.publish(b, self.sample(b))
        self.assertNotEqual(self.objects["SKILL.md"], activation["SKILL.md"])
        self.writes.clear()
        pub.publish(a, self.root, rollback=True)
        self.assertFalse(any(k.startswith("releases/") for k in self.writes))
        self.assertEqual(self.writes[-1], "SKILL.md")
        for name, value in activation.items():
            self.assertEqual(value, self.objects[name])

    def test_keep_last_entry_on_corrupt_or_stale_download(self):
        a, b = "a" * 40, "b" * 40
        pub.publish(a, self.sample(a))
        old = self.objects["SKILL.md"]
        source = self.sample(b)
        for key in (f"releases/{b}/references/show.md", "vibe-yearbook.zip"):
            self.bad = key
            with self.assertRaises(ValueError):
                pub.publish(b, source)
            self.assertEqual(old, self.objects["SKILL.md"])

    def test_post_activation_failure_restores_all_stable_files(self):
        old, new = "1" * 40, "2" * 40
        pub.publish(old, self.sample(old))
        original = self.objects.copy()
        self.active.return_value = old
        read = self.fetch

        def stale(key, *args, **kwargs):
            if key == "SKILL.md" and self.objects[key] != original[key]:
                raise ValueError("wrong response after switch")
            return read(key, *args, **kwargs)

        with patch.object(pub, "fetch", stale), self.assertRaisesRegex(ValueError, "wrong response"):
            pub.publish(new, self.sample(new))
        for key, value in original.items():
            self.assertEqual(self.objects[key], value)

    def test_missing_release_and_malicious_manifest(self):
        with self.assertRaises(KeyError):
            pub.publish("f" * 40, self.root, rollback=True)
        with self.assertRaises(ValueError):
            pub.publish("../../invalid", self.root, rollback=True)
        a = "a" * 40
        source = self.sample(a)
        with (source / pub.INDEX).open("a") as f:
            f.write("1" * 64 + "  ../SKILL.md\n")
        with self.assertRaises(ValueError):
            pub.publish(a, source)
        self.assertFalse(self.writes)


class PutTests(unittest.TestCase):
    @patch.dict(os.environ, YEARBOOK_BUCKET="mock")
    @patch("subprocess.run")
    def test_existing_entry(self, run):
        rev = "c" * 40
        def write(cmd, **kwargs):
            Path(cmd[-1]).write_text(f"[ZIP]({pub.BASE}releases/{rev}/vibe-yearbook.zip)")
            return subprocess.CompletedProcess(cmd, 0)
        run.side_effect = write
        self.assertEqual(pub.active_revision(), rev)

    @patch.dict(os.environ, YEARBOOK_BUCKET="mock")
    @patch("subprocess.run")
    def test_refuse_replacement_and_reject_other_upload_errors(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, stderr="(PreconditionFailed)")
        path = Path("demo.html")
        pub.upload(path, "releases/hash/demo.html", True)
        self.assertEqual(run.call_args.args[0][-2:], ["--if-none-match", "*"])
        with self.assertRaises(RuntimeError):
            pub.upload(path, "demo.html", False)
        self.assertNotIn("--if-none-match", run.call_args.args[0])
        run.return_value = subprocess.CompletedProcess([], 1, stderr="(AccessDenied)")
        with self.assertRaises(RuntimeError):
            pub.upload(path, "releases/hash/demo.html", True)
