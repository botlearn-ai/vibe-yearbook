"""Synthetic MPEG Layer III frames. No audio assets or external encoders required."""
import base64
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from music import MAX_BYTES, mp3_payload


FRAME = bytes.fromhex("fffb9000") + bytes(413)  # 128 kb/s at 44100 Hz
PADDED = bytes.fromhex("fffba200") + bytes(519)  # 160 kb/s, one padding byte


class MusicTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, "private.MP3")

    def test_vbr_without_tags(self):
        audio = FRAME + PADDED + FRAME
        self.path.write_bytes(b"ID3\x04\0\0\0\0\0\x07private" + audio +
                              b"TAGprivate" + bytes(118))
        result = mp3_payload(self.path)
        self.assertEqual(set(result), {"data", "seconds"})
        self.assertEqual(base64.b64decode(result["data"], validate=True), audio)
        self.assertAlmostEqual(result["seconds"], 3 * 1152 / 44100)

    def test_gapless_duration(self):
        info = bytearray(FRAME)
        info[36:44] = b"Info" + bytes(4)
        info[44:48] = b"LAME"
        info[65:68] = ((576 << 12) + 120).to_bytes(3, "big")
        self.path.write_bytes(info + FRAME * 10)
        self.assertAlmostEqual(mp3_payload(self.path)["seconds"], (11520 - 696) / 44100)

    def test_bad_stream(self):
        for data in (b"", b"ID3", FRAME * 2 + b"extra", FRAME * 2 + FRAME[:-1],
                     b"ID3\x04\0\0\x80\0\0\0" + FRAME * 2, b"not audio" + FRAME * 2,
                     FRAME * 2 + bytes.fromhex("fffbf000") + bytes(413)):
            self.path.write_bytes(data)
            with self.subTest(length=len(data)), self.assertRaises(ValueError):
                mp3_payload(self.path)

    def test_bad_file(self):
        self.path.write_bytes(FRAME * 2)
        other = self.path.with_suffix(".txt")
        other.write_bytes(FRAME * 2)
        for path in (other, self.path.with_name("missing.mp3"), self.path.parent):
            with self.assertRaises(ValueError):
                mp3_payload(path)
        with self.path.open("ab") as f:
            f.truncate(MAX_BYTES + 1)
        with self.assertRaisesRegex(ValueError, "16 MiB"):
            mp3_payload(self.path)

    def test_symlink(self):
        self.path.write_bytes(FRAME * 2)
        link = self.path.with_name("linked.mp3")
        try:
            link.symlink_to(self.path)
        except OSError:
            self.skipTest("Symlinks unavailable")
        with self.assertRaises(ValueError):
            mp3_payload(link)
