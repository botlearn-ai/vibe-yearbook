"""Stream local JSON Lines, also rotated or compressed. Never expand a whole file or install a decoder."""
import codecs
from contextlib import contextmanager
import functools
import gzip
import importlib
import io
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import zlib

LOG = re.compile(r"\.(?:jsonl|ndjson)(?:\.\d{1,6})?(?:\.(?:gz|zst|zstd))?$", re.I)
MAX_LINE = 64 * 2**20
MAX_LOG = 8 * 2**30  # decoded


class ZstdDecoderMissing(OSError):
    """Needs Python 3.14, a zstd module, the zstd command or Node 22.15+."""


class DamagedLog(OSError):
    """A truncated or corrupt compressed copy. Lines before the damage were read."""


def is_log(name):
    return bool(LOG.search(name))


def linked(path):
    """A symbolic link or an NTFS junction. Path.is_junction() needs Python 3.12."""
    try:
        info = os.lstat(path)
    except (OSError, ValueError):
        return False
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == 0xA0000003


@functools.lru_cache(None)
def _command():
    tool = shutil.which("zstd")
    if tool:
        return [tool, "-dcq"]
    tool = shutil.which("node")
    if tool:
        command = [tool, str(Path(__file__).with_name("unzstd.cjs"))]
        if not subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode:
            return command
    return None


@contextmanager
def _external(path):
    if not _command():
        raise ZstdDecoderMissing("No Zstandard decoder")
    # Pass the open file. Not every Windows build of zstd can open a name outside the system code page.
    with path.open("rb", buffering=0) as source:
        process = subprocess.Popen(_command(), stdin=source, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, bufsize=2**20)
    done = False
    try:
        yield process.stdout
        done = True
    finally:
        process.stdout.close()
        if not done:
            process.kill()
        code = process.wait()
    if code:
        raise DamagedLog("Damaged Zstandard log")


def _complete(raw):
    """zstandard takes a truncated file for a complete one. Walk its headers (RFC 8878, section 3.1)."""
    def read(at, n):
        raw.seek(at)
        value = raw.read(n)
        if len(value) < n:
            raise EOFError
        return int.from_bytes(value, "little")

    size, at = raw.seek(0, os.SEEK_END), 0
    while at < size:
        if read(at, 4) >> 4 == 0x184D2A5:  # Skippable frame.
            at += 8 + read(at + 4, 4)
            continue
        flags = read(at + 4, 1)
        single = flags >> 5 & 1
        at += 6 - single + (0, 1, 2, 4)[flags & 3] + (single, 2, 4, 8)[flags >> 6]
        last = 0
        while not last:
            block = read(at, 3)
            last = block & 1
            at += 3 + (1 if block >> 1 & 3 == 1 else block >> 3)
        at += 4 * (flags >> 2 & 1)
    if at > size:
        raise EOFError


@contextmanager
def _zstd(raw, path):
    for name in ("compression.zstd", "backports.zstd"):
        try:
            module = importlib.import_module(name)
        except ImportError:
            continue
        with module.open(raw, "rb") as stream:
            yield stream
        return
    try:
        import zstandard
    except ImportError:
        with _external(path) as stream:
            yield stream
        return
    decoder = zstandard.ZstdDecompressor(max_window_size=2**27)
    with io.BufferedReader(decoder.stream_reader(raw, read_across_frames=True), 2**20) as stream:
        yield stream
        _complete(raw)


@contextmanager
def open_log(path):
    """Go by content. Some clients keep the compressed suffix on plain text."""
    try:
        with path.open("rb", buffering=2**20) as raw:
            head = raw.read(4)
            raw.seek(0)
            if head[:2] == b"\x1f\x8b":
                with gzip.open(raw) as stream:
                    yield stream
            elif head == b"\x28\xb5\x2f\xfd" or head[1:] == b"\x2a\x4d\x18" and head[0] >> 4 == 5:
                with _zstd(raw, path) as stream:
                    yield stream
            elif head[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):  # Windows PowerShell exports
                with io.TextIOWrapper(raw, "utf-16", errors="replace") as text:
                    body = text.read(MAX_LINE + 1)
                if len(body) > MAX_LINE:
                    raise DamagedLog("UTF-16 export is too large")
                yield io.BytesIO(body.encode())
            else:
                yield raw
    except Exception as ex:
        # ZstdError is the shared name in every optional module. BadGzipFile is an OSError.
        if isinstance(ex, (EOFError, zlib.error, gzip.BadGzipFile)) or type(ex).__name__ == "ZstdError":
            raise DamagedLog("Damaged compressed log") from ex
        raise


def lines(path, errors):
    """Yield (line number, bytes). Count an oversized line and carry on with the next one."""
    with open_log(path) as stream:
        number = total = 0
        line = stream.readline(MAX_LINE)
        while line:
            number += 1
            total += len(line)
            if total > MAX_LOG:
                raise DamagedLog("Decoded log is too large")
            if len(line) == MAX_LINE and line[-1:] != b"\n":
                errors["oversized_line"] += 1
                while line and line[-1:] != b"\n":
                    line = stream.readline(MAX_LINE)
                    total += len(line)
            else:
                yield number, line
            line = stream.readline(MAX_LINE)


def pieces(path, sizes):
    """Split the decoded data into consecutive values."""
    with open_log(path) as stream:
        for size in sizes:
            value = stream.read(size) if 0 < size <= MAX_LINE else b""
            if len(value) != size or not value:
                raise DamagedLog("Damaged compressed value")
            yield value
