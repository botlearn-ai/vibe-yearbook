#!/usr/bin/env python3
"""Prepare a private yearbook workspace. Use --inputs for an exports-only run."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from analyze import write_local
from collect import nested_file


SCRIPTS = Path(__file__).resolve().parent
LOCAL = ("events.jsonl", "usage.jsonl", "coverage.json", "origins.jsonl")
REPORT = ("stats.json", "leads.md", "projects.json", "sessions.jsonl", "persona.json", "brief.json")
MARKER = ".yearbook-prepare.json"


def checksum(path):
    if nested_file(path) or not path.is_file():
        raise ValueError
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def signature(args, files):
    # Ordered digests keep F1:L... references tied to the correct export.
    parts = [args.year, args.tz, len(args.usage), bool(args.tokscale), sys.version_info[:3], [checksum(p) for p in files],
             checksum(args.aliases) if args.aliases else None,
             checksum(SCRIPTS / "analyze.py"), checksum(SCRIPTS / "usage.py"), checksum(SCRIPTS / "usage_sources.py"),
             checksum(SCRIPTS / "codex_usage.py"), checksum(SCRIPTS / "pricing.py"),
             checksum(SCRIPTS / "price_data.py"), checksum(SCRIPTS / "brief.py")]
    if args.tz == "local":
        parts.extend([os.getenv("TZ"), time.tzname, time.timezone, time.altzone, time.daylight])
        # Be conservative with unknown local time rules or custom zone files.
        if os.name != "posix" or os.getenv("TZ") or not Path("/etc/localtime").is_file():
            return None
        zone = Path("/etc/localtime").stat()
        parts.extend([zone.st_dev, zone.st_ino, zone.st_mtime_ns, zone.st_ctime_ns])
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def owned(folder, names=()):
    """Claim only a new/empty folder. Never overwrite a caller's existing output."""
    if nested_file(folder):
        raise ValueError
    folder.mkdir(mode=0o700, exist_ok=True)
    tag = folder / MARKER
    if not any(folder.iterdir()):
        write_local(tag, json.dumps({"owner": "vibe-yearbook/" + folder.name}))
    if nested_file(tag) or not tag.is_file():
        raise ValueError
    meta = json.loads(tag.read_text(encoding="utf-8"))
    if not isinstance(meta, dict) or meta.get("owner") != "vibe-yearbook/" + folder.name:
        raise ValueError
    for name in names:
        p = folder / name
        if nested_file(p) or (p.exists() and (not p.is_file() or not meta.get("written"))):
            raise ValueError
    return meta


def run(script, args, dest, extra):
    # Never relay diagnostics containing the original messages, paths or arguments.
    cmd = [sys.executable, "-B", SCRIPTS / script, "--year", str(args.year),
           "--tz=" + args.tz, "--out", dest, *extra]
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode:
        raise ValueError
    return bool(result.stderr.strip())


def prepare(args, tmp):
    start = time.monotonic()
    work = args.work
    report = work / "analysis"
    meta = owned(report, REPORT)
    inputs = args.inputs
    usage = args.usage
    info = {}
    partial = undecoded = False
    if not inputs:
        local = owned(work / "local", LOCAL)
        options = ["--device=" + (args.device or "local")]
        if args.jobs:
            options += ["--jobs", str(args.jobs)]
        for source in args.source or []:
            path = Path(source.partition("=")[2]).expanduser().absolute()
            if nested_file(path):
                raise ValueError
            path = path.resolve()
            if path in (*work.parents, work) or any(
                    work / name in (*path.parents, path) for name in ("analysis", "local", "cache")):
                raise ValueError
            options.append("--source=" + source)
        if not args.no_cache:
            owned(work / "cache")
            options += ["--cache", work / "cache"]
        partial = run("collect.py", args, tmp / "local", options)
        coverage = json.loads((tmp / "local/coverage.json").read_text(encoding="utf-8"))
        info.update(jobs=coverage["jobs"], cache=coverage["cache"])
        # Show what was actually scanned so the scope can be narrowed with --source.
        info["sources"] = [dict({k: src[k] for k in ("runtime", "files", "accepted", "usage_records", "unread_files",
                                                     "daily_totals") if k in src},
                                errors=sorted(src["errors"])) for src in coverage["sources"]]
        info["usage"] = coverage["usage"]
        undecoded = any("ZstdDecoderMissing" in src["errors"] for src in coverage["sources"])
        partial |= any(k != "missing" or args.source is not None
                       for src in coverage["sources"] for k in src["errors"])
        inputs = [tmp / "local/events.jsonl"]
        usage = [tmp / "local/usage.jsonl"]

    if args.tokscale:
        usage = [args.tokscale]
    collected = time.monotonic()
    key = None if args.no_cache or partial else signature(args, inputs + usage)
    reuse = (key is not None and meta.get("key") == key and
             all((report / n).is_file() and meta.get(n) == checksum(report / n) for n in REPORT))
    output = report if reuse else tmp / "analysis"
    if not reuse:
        flags = ["--brief"] + (["--aliases", args.aliases] if args.aliases else [])
        for path in usage:
            flags.extend(["--tokscale" if args.tokscale else "--usage", path])
        partial |= run("analyze.py", args, output, [*flags, *inputs])
        if key and signature(args, inputs + usage) != key:
            raise ValueError
        meta.update({name: checksum(output / name) for name in REPORT})
        meta["key"] = None if partial else key

    stats = json.loads((output / "stats.json").read_text(encoding="utf-8"))
    if not stats["messages"]:
        raise ValueError
    # Only promote a full successful collection/analysis. Publish the cache key last.
    if not args.inputs:
        for name in LOCAL:
            os.replace(tmp / "local" / name, work / "local" / name)
        write_local(work / "local" / MARKER, json.dumps(dict(local, written=True)))
    if not reuse:
        for name in REPORT:
            os.replace(output / name, report / name)
        write_local(report / MARKER, json.dumps(dict(meta, written=True)))
    end = time.monotonic()
    info.update({k: stats[k] for k in ("messages", "sessions", "activeDays", "devices")})
    info.update(analysis_reused=reuse, partial=partial,
                seconds=dict(collect=round(collected-start, 3), analysis=round(end-collected, 3),
                             total=round(end-start, 3)))
    print(json.dumps(info))
    if undecoded:
        print("压缩日志没有解码器可用，里面的消息和 Token 都没算进去。先换用 Python 3.14，或装好 zstd 命令或 "
              "Node 22.15 以上版本，再用同一命令重跑。", file=sys.stderr)
    elif partial:
        print("部分记录未能读取（警告，不是失败，结果已生成）。不要重跑，按 coverage.json 和 leads.md "
              "把缺口写进 scope。本次分析不会复用。", file=sys.stderr)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--year", type=int, required=True)
    cli.add_argument("--work", type=Path, required=True)
    cli.add_argument("--tz", default="local", help="local, UTC or a fixed offset, e.g. --tz=-05:00")
    cli.add_argument("--device")
    cli.add_argument("--jobs", type=int, choices=range(1, 5))
    cli.add_argument("--source", action="append", help="LABEL=PATH, repeat for multiple sources")
    cli.add_argument("--inputs", nargs="+", type=Path, help="Only analyze these events.jsonl exports")
    cli.add_argument("--tokscale", type=Path, help="Use one Tokscale graph JSON instead of local usage")
    cli.add_argument("--usage", action="append", type=Path, default=[])
    cli.add_argument("--aliases", type=Path)
    cli.add_argument("--no-cache", action="store_true")
    args = cli.parse_args()
    if args.usage and args.tokscale:
        cli.error("--usage 和 --tokscale 不能混用")
    if args.usage and not args.inputs:
        cli.error("--usage 只适用于 --inputs")
    if args.inputs and (args.source or args.device is not None):
        cli.error("--inputs 只合并指定的采集结果，不能同时指定 --source 或 --device。")
    if not 1 <= args.year <= 9999:
        cli.error("年份无效。")
    os.umask(0o077)
    try:
        args.work = args.work.expanduser().absolute()
        if nested_file(args.work):
            raise ValueError
        args.work.mkdir(mode=0o700, parents=True, exist_ok=True)
        args.work = args.work.resolve()
        if args.inputs:
            args.inputs = [p.expanduser().absolute() for p in args.inputs]
        if args.aliases:
            args.aliases = args.aliases.expanduser().absolute()
        args.usage = [p.expanduser().absolute() for p in args.usage]
        if args.tokscale:
            args.tokscale = args.tokscale.expanduser().absolute()
        for p in (args.inputs or []) + args.usage + ([args.tokscale] if args.tokscale else []) + ([args.aliases] if args.aliases else []):
            if nested_file(p) or not p.is_file() or args.work / "analysis" in p.resolve().parents:
                raise ValueError
        if args.inputs and len({p.resolve() for p in args.inputs}) != len(args.inputs):
            cli.error("--inputs 中同一文件只需传一次。")
        if not args.inputs and args.aliases and args.work / "local" in args.aliases.resolve().parents:
            raise ValueError
        lock = args.work / ".prepare-lock"
        lock.mkdir(mode=0o700)
        try:
            with tempfile.TemporaryDirectory(dir=args.work) as tmp:
                prepare(args, Path(tmp))
        finally:
            lock.rmdir()
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        cli.error("准备失败。检查是否有有效记录、来源和时区是否正确，工作目录应专用且未被占用。不要使用旧结果。")


if __name__ == "__main__":
    main()
