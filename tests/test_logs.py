"""Log files as clients leave them: rotated, compressed, half written or damaged. Synthetic bytes only."""
import base64
import codecs
import collections
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import logs

# Sixty short rows in two compressed frames with checksums, as an appending client writes them.
PACKED = base64.b64decode(
    "KLUv/QRobQMA4oQQEZB9Y4KRVHt3a9jl8Xu6vvIMSyV0TCFDlKUSOqaQIchSCR1TyBhLJXRMIQPsn7HB5tZViv3JZt/Z3/zuexDO"
    "fr4OKKgRwLf/Z+A1qwEROAT/f0MY6QdAksWQQNGAAKVNu18ib34MRausAvphbXAotS/9BGidAgCiQw0RkH1jgpFUe3dr2OXxe7q+"
    "8gxLJXRMIUOcpRI6ppAB9s/YYHPrKsX+ZLPv7G9+9z0I4+zn6xSoEOjr/xnwNQMQZoT/nxEzPoAIfgAIHScgZZxS3I4=")
ROWS = [dict(n=i, text="same words again") for i in range(60)]


def frame(data):
    """A Zstandard frame of raw blocks. It needs no compressor."""
    size = 2**17
    blocks = [data[i:i + size] for i in range(0, len(data), size)] or [b""]
    body = b"".join((len(b) << 3 | (i == len(blocks) - 1)).to_bytes(3, "little") + b for i, b in enumerate(blocks))
    return b"\x28\xb5\x2f\xfd\xa0" + len(data).to_bytes(4, "little") + body


def decoder():
    """Whether this machine can read Zstandard at all."""
    for name in ("compression.zstd", "backports.zstd", "zstandard"):
        try:
            __import__(name)
            return True
        except ImportError:
            pass
    return bool(logs._command())


class LogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def read(self, data, name="a.jsonl", limit=None):
        path = self.root/name
        path.write_bytes(data)
        errors = collections.Counter()
        with mock.patch.object(logs, "MAX_LINE", limit or logs.MAX_LINE):
            found = [(n, line) for n, line in logs.lines(path, errors)]
        path.unlink()  # Windows refuses this while a handle is open.
        return found, errors

    def damaged(self, data, name="a.jsonl"):
        """Rows before the damage are still read."""
        path, found = self.root/name, []
        path.write_bytes(data)
        with self.assertRaises(logs.DamagedLog):
            for _, line in logs.lines(path, collections.Counter()):
                found.append(line)
        path.unlink()
        return found

    def test_names_of_rotated_and_compressed_logs(self):
        for name in ("a.jsonl", "A.JSONL", "a.jsonl.1", "a.jsonl.zst", "a.jsonl.2.gz", "a.ndjson.zstd"):
            self.assertTrue(logs.is_log(name), name)
        for name in ("a.json", "a.jsonl.bak", "a.jsonl.lock", "a.jsonl.record", "a.db", "jsonl"):
            self.assertFalse(logs.is_log(name), name)

    def test_plain_and_gzip(self):
        data = b'{"a":1}\r\n\n{"a":2}'
        expected = [(1, b'{"a":1}\r\n'), (2, b"\n"), (3, b'{"a":2}')]
        self.assertEqual(self.read(data)[0], expected)
        self.assertEqual(self.read(gzip.compress(data), "a.jsonl.gz")[0], expected)
        self.assertEqual(self.read(data, "a.jsonl.zst")[0], expected)  # Not compressed after all.
        self.assertEqual(self.read(b"")[0], [])
        many = b'{"text":"' + os.urandom(60000).hex().encode() + b'"}\n'
        self.assertEqual(self.damaged(gzip.compress(many * 3)[:-9])[0], many)

    def test_windows_utf16_export(self):
        text = '{"text":"喂猫"}\r\n{"text":"x"}\r\n'
        for mark, code in ((codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be")):
            found = self.read(mark + text.encode(code))[0]
            self.assertEqual([json.loads(line)["text"] for _, line in found], ["喂猫", "x"])

    def test_one_huge_line_does_not_hide_the_rest(self):
        found, errors = self.read(b"first\n" + b"x" * 5000 + b"\nlast\n", limit=1024)
        self.assertEqual(found, [(1, b"first\n"), (3, b"last\n")])
        self.assertEqual(errors, {"oversized_line": 1})
        self.assertEqual(self.read(b"x" * 1023 + b"\n", limit=1024)[1], {})

    def test_zstandard_modules_and_commands(self):
        if not decoder():
            self.skipTest("No Zstandard decoder on this machine")
        self.assertEqual([json.loads(line) for _, line in self.read(PACKED, "a.jsonl.zst")[0]], ROWS)
        skipped = b"\x50\x2a\x4d\x18\x03\x00\x00\x00abc"  # A frame that readers must ignore.
        self.assertEqual(self.read(skipped + frame(b"one\n") + frame(b"two\n"))[0], [(1, b"one\n"), (2, b"two\n")])
        self.assertEqual(self.damaged(frame(b"one\n") + frame(b"two\n" * 9)[:-5])[:1], [b"one\n"])
        # Stop early. The reader must close the file and any helper process.
        path = self.root/"early.jsonl.zst"
        path.write_bytes(frame(b"row\n" * 200000))
        stream = logs.lines(path, collections.Counter())
        self.assertEqual(next(stream), (1, b"row\n"))
        stream.close()
        path.unlink()

    def test_each_fallback_decoder(self):
        """Python 3.14 has its own module. Check the commands that older versions use as well."""
        commands = [[tool, "-dcq"] for tool in [shutil.which("zstd")] if tool]
        script = str(SCRIPTS/"unzstd.cjs")
        commands += [[tool, script] for tool in [shutil.which("node")] if tool and not subprocess.run(
            [tool, script], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode]
        if not commands:
            self.skipTest("Neither zstd nor Node 22.15+ is installed")
        for command in commands:
            with self.subTest(command=Path(command[0]).name), mock.patch.object(logs, "_command", lambda: command):
                def external(raw, path):
                    return logs._external(path)
                with mock.patch.object(logs, "_zstd", external):
                    self.assertEqual([json.loads(line) for _, line in self.read(PACKED, "空 格.jsonl.zst")[0]], ROWS)
                    self.assertEqual(self.read(frame(b"one\n") + frame(b"two\n"))[0], [(1, b"one\n"), (2, b"two\n")])
                    self.damaged(PACKED[:-20])
                    self.damaged(PACKED[:40] + b"\xff\xff\xff" + PACKED[43:])

    def test_missing_decoder_is_reported(self):
        blocked = {name: None for name in ("compression.zstd", "backports.zstd", "zstandard")}
        with mock.patch.dict(sys.modules, blocked), mock.patch.object(logs, "_command", lambda: None):
            with self.assertRaises(logs.ZstdDecoderMissing):
                self.read(PACKED)

    def test_values_of_known_size(self):
        path = self.root/"values"
        path.write_bytes(b"onethree")
        self.assertEqual(list(logs.pieces(path, [3, 5])), [b"one", b"three"])
        for sizes in ([3, 6], [0], [logs.MAX_LINE + 1]):
            with self.assertRaises(logs.DamagedLog):
                list(logs.pieces(path, sizes))


if __name__ == "__main__":
    unittest.main()
