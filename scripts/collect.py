#!/usr/bin/env python3
"""Read supported local histories, or explicitly selected exports. Never upload the output."""
import argparse
import collections
import datetime as dt
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from usage import Meter, NATIVE
from clawdb import automation_reason, notice_reason, read_db
from history_cache import HistoryCache, private_directory, signature, source_id

ALIASES = {"kimi": "Kimi Code", "kimicli": "Kimi Code", "kimicode": "Kimi Code",
           "cc": "Claude Code", "claude": "Claude Code", "claudecode": "Claude Code",
           "codex": "Codex", "openclaw": "OpenClaw", "pi": "Pi", "gemini": "Gemini CLI",
           "geminicli": "Gemini CLI", "workbuddy": "WorkBuddy", "opencode": "OpenCode",
           "cursor": "Cursor", "qoder": "Qoder"}
ALIASES.update({re.sub(r"[ _-]", "", name.lower()): name for name in NATIVE})
ALIASES.update(copilot="GitHub Copilot", qodercn="Qoder", qwen="Qwen Code", roo="Roo Code",
               kilo="Kilo CLI", micode="MiMo Code", antigravity="Antigravity CLI")
SPECIAL = {"WorkBuddy", "CodeBuddy", "OpenCode", "Cursor", "Qoder", "GitHub Copilot", "Kilo CLI", "MiMo Code"}
# Only known local transcript layouts, relative to the approved assistant root.
LAYOUTS = {"Qwen Code": ("*/chats/*.jsonl",), "Junie": ("*/events.jsonl",),
           "Kiro": ("*.json", "*.jsonl"), "Amp": ("*.json",), "Command Code": ("*/*.jsonl",),
           "Antigravity CLI": ("*/.system_generated/logs/transcript.jsonl",),
           **{name: ("*/ui_messages.json",) for name in ("Cline", "Roo Code", "Kilo Code")}}
SQL = {".db", ".sqlite", ".sqlite3"}
INVALID = (OSError, ValueError, TypeError, OverflowError, RecursionError, sqlite3.Error)
MACHINE = re.compile(
    r"^(?:<(?:(?:task|agent|subagent)-notification|agent-response|system-reminder|command-name|"
    r"command-message|local-command-|environment_context|permissions instructions|user_instructions|"
    r"turn_aborted|inter_agent_message|skill>|system>|heartbeat>|codex_delegation>|realtime_delegation>|"
    r"recommended_plugins>)|^## referenced chatgpt conversation|^background \(from the session that started|"
    r"^# agents\.md instructions\b|^i hit my usage limit while you were working|^try again$|\[(?:request interrupted|cron:|scheduled |"
    r"automated |internal |system message|subagent |heartbeat\b)|(?:heartbeat_ok|no_reply)$|"
    r"read heartbeat\.md|you are running as a subagent|you are a newly spawned|"
    r"you are running in a cron|# agents\.md instructions for |"
    r"/(?:clear|compact|login|logout|usage|exit|status|model|resume|config|permissions|help)\b)", re.I)
SENSITIVE = re.compile(r"(^|[-_.])(auth|oauth|credentials?|secrets?|passwords?|keys?|cookies?|tokens?|"
                       r"settings|config|credentials-store|env|keychain|ssh|gnupg|wallets?)([-_.]|$)", re.I)


def obj(v):
    return v if isinstance(v, dict) else {}


def text(v):
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        if v.get("type") not in (None, "text", "input_text", "output_text"):
            return ""
        return text(v.get("text", v.get("parts")))
    if isinstance(v, list):
        return "\n".join(filter(None, map(text, v)))
    return ""


def canon(s):
    return ALIASES.get(re.sub(r"[ _-]", "", s.lower()), s)


def timezone(raw):
    if raw == "local":
        return None
    if raw.upper() in ("UTC", "Z"):
        return dt.timezone.utc
    if not re.fullmatch(r"[+-](?:[01]\d|2[0-3]):[0-5]\d", raw):
        raise ValueError("expected ±HH:MM")
    return dt.timezone((1 if raw[0] == "+" else -1) * dt.timedelta(
        hours=int(raw[1:3]), minutes=int(raw[4:])))


def stamp(raw, zone):
    if isinstance(raw, (float, int)) or re.fullmatch(r"\d+(?:\.\d+)?", str(raw)):
        num = float(raw)
        if not math.isfinite(num):
            raise ValueError("invalid timestamp")
        while num >= 1e11:
            num /= 1000
        return dt.datetime.fromtimestamp(num, zone or dt.timezone.utc).astimezone(zone)
    # Python 3.9 accepts only three or six fractional digits.
    value = str(raw).strip().replace("Z", "+00:00")
    value = re.sub(r"(T\d\d:\d\d:\d\d)\.(\d+)", lambda m: m[1] + "." + m[2][:6].ljust(6, "0"), value)
    moment = dt.datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=zone)
    return moment.astimezone(zone)


def restricted(p):
    return p.is_symlink() or (getattr(p, "is_junction", lambda: False)()) or bool(SENSITIVE.search(p.name))


def nested_file(p):
    # macOS /tmp and /var are OS aliases for /private/tmp and /private/var.
    aliases = (Path("/tmp"), Path("/var")) if sys.platform == "darwin" else ()
    return any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
               for part in (p,) + tuple(p.parents)
               if not (part in aliases and part.resolve() == Path("/private")/part.name))


def paths(root, runtime, auto, stats):
    """Avoid expanding wildcards outside the runtime's transcript roots."""
    if root.is_file():
        yield root
        return
    allowed = {
        "Codex": ("sessions", "archived_sessions", "sqlite"),
        "Claude Code": ("projects",), "OpenClaw": ("agents",),
        "Kimi Code": ("sessions",), "Gemini CLI": ("tmp",), "Pi": ("sessions",)}
    def error(ex):
        stats["errors"][type(ex).__name__] += 1
    for top, dirs, files in os.walk(root, onerror=error, followlinks=False):
        d = Path(top)
        parts = d.relative_to(root).parts
        dirs[:] = [n for n in dirs if not restricted(d/n) and n.lower() not in
                   {"node_modules", ".git", "subagents", "plugins", "cache", "skills", "backups", "__pycache__"}]
        if auto:
            if not parts:
                dirs[:] = [n for n in dirs if n in allowed[runtime]]
            if runtime == "OpenClaw" and len(parts) >= 2:
                dirs[:] = [n for n in dirs if len(parts) == 2 and n in ("sessions", "agent")]
            if runtime == "Gemini CLI" and len(parts) >= 2:
                dirs[:] = [n for n in dirs if len(parts) == 2 and n == "chats"]
            if runtime == "Claude Code" and len(parts) >= 2:
                dirs[:] = []
        for name in files:
            p = d/name
            if restricted(p) or not p.is_file() or name.startswith(("agent-", "subagent-")):
                continue
            if auto:
                if runtime == "Kimi Code" and (name != "wire.jsonl" or not (
                        len(parts) == 3 or (len(parts) == 5 and parts[3] == "agents"))):
                    continue
                if runtime == "Codex":
                    if parts and parts[0] in ("sessions", "archived_sessions") and ".jsonl" not in name:
                        continue
                    if not parts and not re.fullmatch(r"(?:state|thread_history)(?:_\d+)?\.sqlite|history\.jsonl", name):
                        continue
                    if parts and parts[0] == "sqlite" and not re.fullmatch(r"codex[^/]*\.db", name):
                        continue
                if runtime == "OpenClaw" and not (
                    len(parts) == 3 and ((parts[-1] == "sessions" and (name.endswith(".jsonl") or name == "sessions.json")) or
                    (parts[-1] == "agent" and name == "openclaw-agent.sqlite"))):
                    continue
                if runtime == "Gemini CLI" and d.name != "chats":
                    continue
                if runtime in ("Claude Code", "Pi") and not name.endswith(".jsonl"):
                    continue
                if runtime == "Claude Code" and not parts and name != "history.jsonl":
                    continue
            if p.suffix.lower() in SQL | {".json", ".jsonl", ".ndjson"}:
                yield p
            elif ".jsonl." in name:
                stats["excluded"]["archived_or_compressed_files"] += 1


def rows(path, stats, with_lines=False):
    with path.open("rb") as stream:
        if path.suffix.lower() == ".json":
            content = json.load(stream)
            for row in content if isinstance(content, list) else [content]:
                yield (None, row) if with_lines else row
        else:
            for n, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line.decode("utf-8-sig"))
                    yield (n, row) if with_lines else row
                except (ValueError, RecursionError):
                    stats["errors"]["invalid_json_line"] += 1


def first(row, fields):
    for k in fields:
        if row.get(k) is not None:
            return row[k]
    return None


def automated(r):
    if any(r.get(k) for k in ("isSidechain", "isMeta", "isCompactSummary", "isAutomation",
                               "isSubagent", "isAutomated", "isSynthetic", "is_cron",
                               "parentAgentId", "parent_agent_id", "automationId", "automation_id",
                               "scheduleId", "schedule_id", "subagentId", "forkedFrom", "internal",
                               "isHeartbeat", "isCron", "isGroup", "groupId")):
        return True
    source = [r.get(k) for k in ("source", "origin", "promptSource", "turnOrigin", "sessionKey",
                                "thread_source", "provenance", "threadSource", "chatType", "kind")]
    if not any(source):
        return False
    return bool(re.search(r"cron|sub[ _-]?agent|automati(?:on|c)|scheduled|heartbeat|task.notification|"
                          r"guardian.review|delegat|inter.session|\bsystem\b|:group:|:channel:|\bgroup\b|"
                          r"\bexec\b",
                          str(source), re.I))


def openclaw_filter(value):
    # External metadata can identify another person even in a two-person thread.
    if re.search(r"(?im)^\s*(?:sender|conversation info|forwarded message context|replied message|"
                 r"inbound context)\s*\(untrusted metadata\)|^\s*\[(?:whatsapp|telegram|discord|"
                 r"signal|slack|feishu|imessage|matrix|wechat)\b", value):
        return ""
    return value


def external(r):
    key = str(r.get("sessionKey") or r.get("session_key") or "")
    if re.search(r"(^|:)(channel|group|thread|dm|direct|acp|hook|webhook|telegram|discord|whatsapp|slack)(:|$)",
                 key, re.I):
        return True
    channel = r.get("channel") or r.get("lastChannel") or obj(r.get("origin")).get("provider")
    return bool((channel and str(channel).lower() not in ("webchat", "internal", "cli", "tui", "control-ui"))
                or any(r.get(k) for k in ("sender", "senderId", "sender_id", "groupId", "isGroup", "senderName")))


def records(path, runtime, stats, blocked, projects):
    ids = ("sessionId", "session_id", "threadId", "thread_id", "session", "conversation_id", "conversationId")
    times = ("timestamp", "ts", "created_at", "createdAt", "time", "create_time", "created_at_ms", "date")
    sid, project = path.stem, ""
    if path.name in ("ui_messages.json", "events.jsonl"):
        sid = path.parent.name
    if runtime == "Antigravity CLI" and path.name == "transcript.jsonl":
        sid = path.parent.parent.parent.name
    if runtime == "Kimi Code" and path.name == "wire.jsonl":
        sid = path.parent.name
        if path.parent.parent.name == "agents":
            sid = path.parent.parent.parent.name + ":" + sid
    def unpack(r, session, project):
        if not isinstance(r, dict):
            return
        typ = r.get("type")
        session = first(r, ids) or session
        project = r.get("cwd") or r.get("project") or project
        msg = obj(r.get("message")) or r
        if runtime == "OpenClaw":
            blocked_turn = (automation_reason(r) or automation_reason(msg) or automated(r)
                            or automated(msg) or external(r) or external(msg))
            if msg.get("role") == "user":
                blocked_turn = blocked_turn or not clean({"text": msg.get("content", msg.get("text"))}, runtime)
            stats["meter"].observe(r, session, bool(blocked_turn))
            reason = automation_reason(r)
            if reason:
                stats["excluded"][reason] += 1
                return
        if automated(r):
            stats["excluded"]["machine_or_delegated"] += 1
            return
        for k in ("messages", "conversations", "sessions", "events", "turns", "chats"):
            if isinstance(r.get(k), list):
                for child in r[k]:
                    yield from unpack(child, first(r, ids) or r.get("id") or session, project)
                return
        if isinstance(r.get("mapping"), dict):
            for node in r["mapping"].values():
                yield from unpack(obj(node).get("message"), first(r, ids) or r.get("id") or session, project)
            return
        if typ in ("event_msg", "response_item"):
            msg = obj(r.get("payload"))
        if msg is not r:
            reason = automation_reason(msg) if runtime == "OpenClaw" else None
            if reason or automated(msg):
                stats["excluded"][reason or "machine_or_delegated"] += 1
                return
        if runtime != "OpenClaw":
            stats["meter"].observe(r, session)
        if runtime == "Kimi Code" and msg.get("type") == "TurnBegin":
            msg = {"role": "user", "content": obj(msg.get("payload")).get("user_input")}
        when = first(r, times) or first(msg, times)
        role = msg.get("role") or obj(msg.get("author")).get("role") or r.get("role")
        if role and str(role).lower() not in ("user", "human"):
            return
        if typ == "event_msg" and msg.get("type") != "user_message":
            return
        value = None
        if runtime == "Claude Code" and "display" in r and "sessionId" in r:
            pastes = obj(r.get("pastedContents"))
            value = re.sub(r"\[Pasted text #(\d+)[^\]]*\]",
                           lambda m: text(obj(pastes.get(m[1])).get("content")), text(r["display"]))
        elif role or msg.get("type") in ("user", "human", "user_message", "userMessage") or typ == "user":
            value = first(msg, ("content", "text", "parts", "message", "input", "display"))
        elif runtime == "Codex" and {"session_id", "ts", "text"} <= r.keys():
            value = r["text"]
        elif {"ts", "runtime", "session", "text", "device", "project"} <= r.keys():
            value = r["text"]
        if value is None:
            return
        if runtime == "OpenClaw" and (external(r) or external(msg)):
            stats["excluded"]["external_sender"] += 1
            return
        yield {"session": session, "project": project, "ts": when, "text": text(value)}
    for line, r in rows(path, stats, with_lines=True):
        if not isinstance(r, dict):
            continue
        if runtime == "OpenClaw" and path.name == "sessions.json" and path.parent.name == "sessions":
            for key, item in r.items():
                if not isinstance(item, dict) or not item.get("sessionId"):
                    continue
                meta = dict(item, sessionKey=key)
                if automation_reason(meta) or automated(meta) or external(meta):
                    blocked.add(str(item["sessionId"]))
            continue
        typ = r.get("type")
        if typ in ("session_meta", "session"):
            meta = obj(r.get("payload")) or r
            sid = meta.get("id") or first(meta, ids) or sid
            project = meta.get("cwd") or project
            if automated(meta) or automated(r) or (
                    runtime == "OpenClaw" and (external(meta) or automation_reason(meta) or automation_reason(r))):
                blocked.add(str(sid))
                stats["excluded"]["machine_session"] += 1
                return
            continue
        if runtime == "Gemini CLI" and r.get("sessionId"):
            sid = r["sessionId"]
        for row in unpack(r, sid, project):
            row["line"] = line
            yield row


def codex_db(path, blocked, projects, stats):
    if any(path.with_name(path.name+s).is_symlink() for s in ("-wal", "-shm", "-journal")):
        raise ValueError("Linked database companion")
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        cols = {row[1] for row in db.execute("PRAGMA table_info(threads)")}
        if "id" in cols:
            selected = [k for k in ("id", "source", "cwd", "thread_source") if k in cols]
            for row in db.execute("SELECT " + ",".join(selected) + " FROM threads"):
                record = dict(zip(selected, row))
                if automated(record):
                    blocked.add(str(row[0]))
                if record.get("cwd"):
                    projects[str(row[0])] = record["cwd"]
        if any(r[1] == "thread_id" for r in db.execute("PRAGMA table_info(automation_runs)")):
            blocked.update(str(r[0]) for r in db.execute("SELECT thread_id FROM automation_runs"))
            cols.add("automation_runs")
        items = {r[1] for r in db.execute("PRAGMA table_info(thread_items)")}
        if {"thread_id", "created_at_ms", "item_json", "item_type"} <= items:
            sql = "SELECT thread_id,created_at_ms,item_json FROM thread_items WHERE item_type IN ('userMessage','user_message')"
            for sid, stamp_ms, raw in db.execute(sql):
                try:
                    item = obj(json.loads(raw))
                except (TypeError, ValueError):
                    stats["errors"]["invalid_db_row"] += 1
                    continue
                if automated(item) or item.get("role") not in (None, "user"):
                    stats["excluded"]["machine_or_delegated"] += 1
                    continue
                yield {"session": sid, "ts": stamp_ms, "text": text(item.get("content", item.get("text")))}
        elif not cols:
            stats["errors"]["unsupported_sqlite"] += 1


def defaults():
    h = Path.home()
    base = [("Claude Code", Path(os.getenv("CLAUDE_CONFIG_DIR") or h/".claude")),
            ("Codex", Path(os.getenv("CODEX_HOME") or h/".codex")),
            ("Kimi Code", h/".kimi"), ("Kimi Code", h/".kimi-code"),
            ("Gemini CLI", h/".gemini"), ("Pi", h/".pi"/"agent"),
            ("OpenClaw", Path(os.getenv("OPENCLAW_STATE_DIR") or h/".openclaw"))]
    return base


# Desktop clients wrap the typed request in ambient context. Keep only what the person typed.
REQUEST = re.compile(r"(?m)^## My request(?: for [^\n:]+)?:[ \t]*\n?")


def _clean(row, label):
    body = text(row.get("text")).strip()
    marks = list(REQUEST.finditer(body))
    if marks and (body.startswith(("# ", "<in-app-browser-context", "<")) or marks[0].start() > 0):
        body = body[marks[-1].end():]
        body = re.sub(r"(?s)<image\b[^>]*>.*?</image>|<image\b[^>]*/>", "", body).strip()
    if label == "OpenClaw":
        body = openclaw_filter(body)
    body = re.sub(r"(?s)<(paseo-system|chat-history-summary|system-reminder)\b[^>]*>.*?</\1>", "", body)
    body = re.sub(r"\[Image #\d+\]", "", body).strip()
    if label == "OpenClaw":
        reason = notice_reason(body)
        if reason:
            return "", reason
    # A whole message wrapped in one tag block is an app or agent notice, not typing.
    if re.fullmatch(r"(?s)<([a-z][\w-]*)\b[^>]*>.*</\1>\s*", body):
        return "", "empty_or_injected"
    machine = MACHINE.search(body)
    if label == "OpenClaw" and machine and machine.group().lower() == "read heartbeat.md":
        machine = None  # Specific poll syntax checked above. Keep questions about the file.
    if machine or "<agent-response>" in body:
        return "", "empty_or_injected"
    return body, "empty_or_injected" if not body else None


def clean(row, label):
    return _clean(row, label)[0]


def _source_files(path, runtime, auto, stats):
    path = path.expanduser().absolute()
    if nested_file(path) or restricted(path) or path == Path.home() or not path.name:
        stats["errors"]["unauthorized_or_link"] += 1
        return []
    if sys.platform == "darwin" and len(path.parts) > 1 and path.parts[1] in ("tmp", "var"):
        path = path.resolve()
    if not path.exists():
        stats["errors"]["missing"] += 1
        return []
    if auto and runtime == "Cline" and path.name == "sessions":
        return sorted(f for f in path.glob("*/*.messages.json")
                      if f.is_file() and not nested_file(f) and not restricted(f))
    if auto and runtime in LAYOUTS and path.is_dir():
        return sorted(f for pattern in LAYOUTS[runtime] for f in path.glob(pattern)
                      if not nested_file(f) and not restricted(f) and f.is_file())
    if runtime in SPECIAL:
        from workbuddy import source_files
        return list(source_files(runtime, path))
    return sorted(paths(path, runtime, auto, stats),
                  key=lambda p: (p.suffix not in SQL, p.name == "history.jsonl"))


def _read_file(file, runtime, stats, blocked, projects):
    if runtime in SPECIAL or (runtime == "Kiro" and file.suffix.lower() in SQL):
        from workbuddy import read_file
        yield from read_file(runtime, file, stats)
    elif file.suffix.lower() in SQL:
        if runtime == "OpenClaw":
            yield from read_db(file, stats["excluded"], stats["meter"])
        elif runtime == "Codex":
            yield from codex_db(file, blocked, projects, stats)
        else:
            stats["errors"]["unsupported_sqlite"] += 1
    else:
        yield from records(file, runtime, stats, blocked, projects)


def _file_rows(file, runtime, year, zone, cutoff, blocked, projects, cache, totals):
    meter = Meter(runtime, stamp, year, zone, cutoff)
    if nested_file(file):
        totals["reads"] += 1
        return [], {}, {"unauthorized_or_link": 1}, meter
    fingerprint = source_id(file) if cache else None
    key = str(file)
    saved = cache.previous.get(key) if fingerprint else None
    if saved and saved["stat"] == fingerprint:
        rows = [(dt.datetime.fromisoformat(when), sid, text, project, line, None)
                for when, sid, text, project, line in saved["rows"]]
        if all(row[0] <= cutoff for row in rows) and source_id(file) == fingerprint:
            cache.current[key] = saved
            totals["hits"] += 1
            meter.calls = saved["calls"]
            meter.skips.update(saved["skips"])
            return rows, saved["excluded"], {}, meter

    totals["reads"] += 1
    stats = {"excluded": collections.Counter(), "errors": collections.Counter(), "meter": meter}
    excluded = stats["excluded"]
    rows = []
    try:
        for row in _read_file(file, runtime, stats, blocked, projects):
            body, reason = _clean(row, runtime)
            if reason:
                excluded[reason] += 1
                continue
            try:
                moment = stamp(row.get("ts"), zone)
            except INVALID:
                excluded["missing_or_invalid_date"] += 1
                continue
            if moment > cutoff:
                excluded["after_cutoff"] += 1
                continue
            if moment.year != year:
                excluded["other_year"] += 1
                continue
            sid = str(row.get("session") or file.stem)
            rows.append((moment, sid, body, row.get("project"), row.get("line"), row.get("_legacy_path")))
    except INVALID + (ImportError, KeyError) as ex:
        stats["errors"][type(ex).__name__] += 1
    if not rows and not meter.calls:
        excluded["sources_no_matching_inputs"] += 1
    # A file that changes session eligibility or contains future timestamps must
    # be re-read. DB metadata and the OpenClaw session registry are never cached.
    if (fingerprint and not meter.skips["future"] and not stats["errors"] and not excluded["machine_session"]
            and not excluded["after_cutoff"] and not excluded["missing_or_invalid_date"]
            and source_id(file) == fingerprint):
        cache.current[key] = {"stat": fingerprint, "excluded": excluded, "calls": meter.calls, "skips": meter.skips,
                              "rows": [[d.isoformat(), sid, body, p, line]
                                       for d, sid, body, p, line, _ in rows]}
    return rows, excluded, stats["errors"], meter


def _runtime(task):
    runtime, sources, year, zone, cutoff, device, root, version = task
    # A DB or session registry can block an entire session in another source.
    # Resolve these relationships only after all sources of this runtime ran.
    blocked, projects = set(), {}
    cache = HistoryCache(root, device, runtime, version) if root else None
    totals = collections.Counter(hits=0, reads=0)
    batches = []
    for n, stats, files in sources:
        values = []
        calls = []
        stats["usage_skipped"] = collections.Counter()
        for file in files:
            rows, excluded, errors, meter = _file_rows(file, runtime, year, zone, cutoff, blocked,
                                                projects, cache, totals)
            calls.extend(meter.calls)
            stats["usage_skipped"].update(meter.skips)
            stats["excluded"].update(excluded)
            stats["errors"].update(errors)
            if rows:
                values.append((str(file), rows))
        batches.append((n, stats, values, calls))
    result = []
    for n, stats, values, calls in batches:
        stats["_usage"] = [call for sid, call in calls if sid not in blocked]
        stats["usage_records"] = len(stats["_usage"])
        accepted = []
        for file, rows in values:
            for moment, sid, body, project, line, legacy in rows:
                if sid in blocked:
                    stats["excluded"]["machine_session"] += 1
                    if cache:
                        cache.current.pop(file, None)
                    continue
                accepted.append((moment, runtime, sid, body, project or projects.get(sid) or "",
                                 stats, file, line, legacy))
        result.append((n, stats, accepted))
    if cache:
        cache.save()
    return result, totals


def _workers(groups, requested):
    active = [files for sources in groups.values() for _, _, files in sources if files]
    count = sum(any(files for _, _, files in items) for items in groups.values())
    if requested:
        return max(1, min(requested, count))
    # Starting interpreters can be slower than scanning a few small exports.
    if count < 2:
        return 1
    if sum(map(len, active)) < 64:
        try:
            if sum(f.stat().st_size for files in active for f in files) < 2**21:
                return 1
        except OSError:
            return 1
    return min(count, os.cpu_count() or 1, 4)


def gather(args, zone, sources, origins=None, usage=None):
    cutoff = dt.datetime.now(dt.timezone.utc)
    root = getattr(args, "cache", None)
    if root:
        root = private_directory(root, nested_file)
    version = signature(args.year, args.tz) if root else None
    groups = collections.defaultdict(list)
    for i, (label, path) in enumerate(sources):
        runtime = canon(label)
        stats = dict(runtime=runtime, files=0, accepted=0, excluded=collections.Counter(), errors=collections.Counter())
        try:
            files = _source_files(path, runtime, not args.source, stats)
        except INVALID + (ImportError, KeyError) as ex:
            stats["errors"][type(ex).__name__] += 1
            files = []
        stats["files"] = len(files)
        groups[runtime].append((i, stats, files))

    jobs = _workers(groups, getattr(args, "jobs", None))
    tasks = [(name, items, args.year, zone, cutoff, args.device, root, version)
             for name, items in groups.items()]
    if jobs > 1:
        from concurrent.futures import ProcessPoolExecutor
        from concurrent.futures.process import BrokenProcessPool
        try:
            with ProcessPoolExecutor(max_workers=jobs) as pool:
                completed = list(pool.map(_runtime, tasks))
        except (BrokenProcessPool, PermissionError, NotImplementedError):
            jobs = 1
    if jobs == 1:
        completed = list(map(_runtime, tasks))
    parts, totals = [], collections.Counter(hits=0, reads=0)
    for part, counts in completed:
        parts.extend(part)
        totals.update(counts)
    # Restore original --source order before the stable chronological sort.
    parts.sort(key=lambda item: item[0])
    stats_list = [stats for _, stats, _ in parts]
    for stats in stats_list:
        calls = stats.pop("_usage")
        if usage is not None:
            usage.extend(calls)
    result = [row for _, _, batch in parts for row in batch]
    events, seen = [], {}
    # Only report aggregate hints. Repetition alone is never proof of automation.
    repeats = {}
    for moment, rt, sid, body, project, stat, file, line, legacy in sorted(result, key=lambda e:e[0]):
        uid = hashlib.sha256((rt + "\0" + sid).encode()).hexdigest()[:24]
        key = (uid, body)
        last_seen = seen.get(key)
        if last_seen:
            old, previous = last_seen
            if (moment-old).total_seconds() <= (2 if file != previous else 0.5):
                stat["excluded"]["duplicate"] += 1
                continue
        seen[key] = (moment, file)
        if last_seen:
            gap = (moment - last_seen[0]).total_seconds()
            count, interval, regular = repeats.get(key, (1, gap, gap >= 60))
            repeats[key] = (count + 1, interval, regular and abs(gap - interval) <= 5)
        name = re.split(r"[/\\]", str(project).rstrip("/\\"))[-1]
        events.append(dict(ts=moment.isoformat(), runtime=rt, session=uid,
                           device=args.device, project=name, text=body))
        if origins is not None:
            origins.append({"path": legacy or file, "line": line})
        stat["accepted"] += 1
    review = collections.Counter()
    for count, _, regular in repeats.values():
        if count >= 10 or (regular and count >= 4):
            review["regular" if regular else "frequent"] += count
    coverage = dict(review_repeated_messages=review, jobs=jobs, cache=dict(totals, enabled=bool(root)),
                    year=args.year, cutoff=cutoff.astimezone(zone).isoformat(), tz=args.tz, device=args.device, events=len(events),
                    sessions=len({e["session"] for e in events}),
                    by_runtime=collections.Counter(e["runtime"] for e in events), sources=stats_list,
                    limits=["Only readable, timestamped user text. Deleted and unsupported histories are not counted.",
                            "Heuristics may miss automated or copied messages. External OpenClaw senders are excluded.",
                            "Near-identical input in a session is deduplicated within 0.5 s, or 2 s across files.",
                            "Check source counts. A discovered location may yield no compatible conversations."])
    return events, coverage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tz", default="local", help="local, UTC, or fixed ±HH:MM, e.g. --tz=-05:00")
    parser.add_argument("--source", action="append", help="LABEL=PATH (repeatable). Disables auto-discovery.")
    parser.add_argument("--device", default="local", help="Non-identifying device nickname")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), help="Runtime workers (default: auto, up to 4)")
    parser.add_argument("--cache", type=Path, help="Optional private cache for unchanged JSONL and NDJSON")
    args = parser.parse_args()
    try:
        zone = timezone(args.tz)
        if not 1 <= args.year <= 9999:
            raise ValueError("invalid year")
        if args.source:
            sources = []
            for value in args.source:
                label, _, path = value.partition("=")
                if not path or not label.strip():
                    parser.error("--source requires LABEL=PATH")
                sources.append((label.strip(), Path(path)))
        else:
            sources = defaults()
            try:
                import workbuddy
                sources.extend(workbuddy.defaults())
            except ImportError:
                print("Optional workbuddy.py missing. Only core adapters available.", file=sys.stderr)
        if nested_file(args.out.absolute()):
            parser.error("Choose a private output directory without links")
        args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
        output = args.out/"events.jsonl"
        details = args.out/"coverage.json"
        locations = args.out/"origins.jsonl"
        usage_file = args.out/"usage.jsonl"
        if any(p.exists() or p.is_symlink() for p in (output, details, locations, usage_file)):
            parser.error("Output exists. Choose another working directory.")
        origins = []
        calls = []
        events, coverage = gather(args, zone, sources, origins, calls)
        def private(path, flags):
            return os.open(path, flags, 0o600)
        with open(output, "x", encoding="utf-8", opener=private) as stream:
            for event in events:
                stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        with open(usage_file, "x", encoding="utf-8", opener=private) as stream:
            for call in calls:
                stream.write(json.dumps(call) + "\n")
        with open(locations, "x", encoding="utf-8", opener=private) as stream:
            for origin in origins:
                stream.write(json.dumps(origin) + "\n")
        with open(details, "x", encoding="utf-8", opener=private) as stream:
            json.dump(coverage, stream, ensure_ascii=False, indent=2)
        print(json.dumps({k:coverage[k] for k in ("events","sessions","by_runtime")}))
    except INVALID as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
