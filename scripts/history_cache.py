"""Private, per-device caches of filtered yearbook rows. Never deserialize code."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import time

from logs import is_log


def private_directory(root, linked):
    root = root.expanduser().absolute()
    if linked(root):
        raise ValueError("Cache path must not contain links")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = root.stat()
    if not stat.S_ISDIR(st.st_mode) or (os.name == "posix" and
            (st.st_uid != os.getuid() or st.st_mode & 0o077)):
        raise ValueError("Choose a dedicated private cache directory (mode 0700)")
    return root.resolve()


def digest(fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=True).encode()).hexdigest()


def signature(year, tz):
    # Expire cached interpretations when the parser, year or local zone changes.
    local = None
    if tz == "local":
        local = [os.environ.get("TZ"), time.tzname, time.timezone, time.altzone, time.daylight,
                 [str(dt.datetime(year, m, 2, 12).astimezone().utcoffset()) for m in range(1, 13)]]
        if os.name == "posix" and Path("/etc/localtime").is_file():
            local.append(_stat(Path("/etc/localtime").stat()))
    parser = hashlib.sha256()
    for name in ("history_cache.py", "collect.py", "logs.py", "workbuddy.py", "agent_stores.py", "clawdb.py", "usage.py",
                 "usage_sources.py", "codex_usage.py", "pricing.py", "price_data.py"):
        path = Path(__file__).with_name(name)
        if path.is_file():
            parser.update(path.read_bytes())
    return digest((parser.hexdigest(), sys.version_info[:3], year, tz, local))


def _stat(s):
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def source_id(path):
    """A hit still requires current read access. Do not cache live databases."""
    if not is_log(path.name):
        return None
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(path, flags)
        try:
            return _stat(os.fstat(fd))
        finally:
            os.close(fd)
    except OSError:
        return None


class HistoryCache:
    """One atomic snapshot per device/runtime. Retire missing or rejected sources."""
    def __init__(self, root, device, runtime, version):
        self.path = root / ("yearbook-" + digest([device, runtime]) + ".cache")
        self.version = version
        self.previous = {}
        self.current = {}
        try:
            st = self.path.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or (os.name == "posix" and
                    (st.st_uid != os.getuid() or st.st_mode & 0o077)):
                raise PermissionError("Cache entry must be a private regular file")
            flags = getattr(os, "O_NOFOLLOW", 0)
            with open(self.path, "rb", opener=lambda p, f: os.open(p, f | flags)) as f:
                header = f.readline(66).strip()
                data = f.read()
            if hashlib.sha256(data).hexdigest().encode() == header:
                old = json.loads(data)
                if old.get("version") == version and isinstance(old.get("files"), dict):
                    self.previous = old["files"]
        except (FileNotFoundError, ValueError, RecursionError, AttributeError):
            pass

    def save(self):
        if self.previous == self.current and (self.current or not self.path.exists()):
            return
        blob = json.dumps({"version": self.version, "files": self.current},
                          separators=(",", ":")).encode()
        fd, tmp = tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(hashlib.sha256(blob).hexdigest().encode() + b"\n")
                stream.write(blob)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
            raise
