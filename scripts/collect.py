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
from usage import Meter, NATIVE, SOURCES, digest
from usage_sources import scope_of
from claude_history import recover
from clawdb import automation_reason, notice_reason, read_db, turn_scope
from codex_usage import born
from completeness import describe
from history_cache import HistoryCache, private_directory, signature, source_id
from logs import is_log, lines, linked

ALIASES = {"kimi": "Kimi Code", "kimicli": "Kimi Code", "kimicode": "Kimi Code",
           "cc": "Claude Code", "claude": "Claude Code", "claudecode": "Claude Code",
           "codex": "Codex", "openclaw": "OpenClaw", "pi": "Pi", "gemini": "Gemini CLI",
           "geminicli": "Gemini CLI", "workbuddy": "WorkBuddy", "opencode": "OpenCode",
           "cursor": "Cursor", "qoder": "Qoder"}
ALIASES.update({re.sub(r"[ _-]", "", name.lower()): name for name in NATIVE})
ALIASES.update(copilot="GitHub Copilot", qodercn="Qoder", qwen="Qwen Code", roo="Roo Code",
               kilo="Kilo CLI", micode="MiMo Code", antigravity="Antigravity CLI", dsh="DeepSeek Harness")
SPECIAL = {"WorkBuddy", "CodeBuddy", "OpenCode", "Cursor", "Qoder", "GitHub Copilot", "Kilo CLI", "MiMo Code",
           "Hermes", "DeepSeek Harness"}
# Only known local transcript layouts, relative to the approved assistant root.
LAYOUTS = {"Qwen Code": ("*/chats/*.jsonl",), "Junie": ("*/events.jsonl",),
           "Kiro": ("*.json", "*.jsonl"), "Amp": ("*.json",), "Command Code": ("*/*.jsonl",),
           "Antigravity CLI": ("brain/*/.system_generated/logs/transcript.jsonl", "conversations/*.db"),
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


# Tool output fills most of a Codex rollout. Skip rows that hold neither typed text nor counters.
CODEX_NOISE = re.compile(
    rb'\{"timestamp":"[^"]{1,40}",(?:"ordinal":\d+,)?"type":"(?:response_item|event_msg)","payload":\{"type":"'
    rb'(?:(?!(?:message|user_message|token_count|task_started|task_complete|turn_aborted)")'
    rb'|message",(?:"id":(?:"[^"]{0,200}"|null),)?"role":"(?:assistant|developer|system)")')


def no_usage(line):
    return b'"usage"' not in line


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
    return linked(p) or bool(SENSITIVE.search(p.name))


def nested_file(p):
    # macOS /tmp and /var are OS aliases for /private/tmp and /private/var.
    aliases = (Path("/tmp"), Path("/var")) if sys.platform == "darwin" else ()
    return any(linked(part) for part in (p,) + tuple(p.parents)
               if not (part in aliases and part.resolve() == Path("/private")/part.name))


def real(path):
    """Dotfile managers often link an assistant's whole folder. Links inside it stay excluded."""
    try:
        return path.resolve() if nested_file(path) else path
    except (OSError, RuntimeError):
        return path


# Top-level folders worth entering in each assistant's own directory.
ROOTS = {"Codex": ("sessions", "archived_sessions", "sqlite"), "Claude Code": ("projects", "transcripts"),
         "OpenClaw": ("agents",), "Kimi Code": ("sessions",), "Gemini CLI": ("tmp",), "Pi": ("sessions",)}
CHECKPOINT = re.compile(r"\.checkpoint\.[0-9a-f-]{36}\.jsonl", re.I)


def expected(runtime, parts, name):
    """Known transcript locations below an assistant's own directory."""
    depth = len(parts)
    if runtime == "Codex":
        if parts and parts[0] != "sqlite":
            return is_log(name)
        return bool(re.fullmatch(r"codex[^/]*\.db" if parts else
                                 r"(?:state|thread_history)(?:_\d+)?\.sqlite|history\.jsonl", name))
    if runtime == "Claude Code":
        if not parts:
            return name == "history.jsonl"
        return is_log(name) and (parts[0] == "transcripts" or depth == 2 or
                                 "subagents" in parts and name.startswith("agent-"))
    if runtime == "Kimi Code":
        return name == "wire.jsonl" and (depth == 3 or depth == 5 and parts[3] in ("agents", "subagents"))
    if runtime == "Gemini CLI":
        return depth == 3 and parts[2] == "chats" and (is_log(name) or name.endswith(".json"))
    if runtime == "OpenClaw":
        if parts[2:] == ("agent",):
            return name == "openclaw-agent.sqlite"
        # Resets and deletions keep the transcript under a dated suffix.
        return parts[2:3] == ("sessions",) and (name == "sessions.json" or ".jsonl" in name and not (
            name.endswith((".json", ".json.migrated")) or CHECKPOINT.search(name)))
    return is_log(name)


def paths(root, runtime, auto, stats):
    """Avoid expanding wildcards outside the runtime's transcript roots."""
    if root.is_file():
        yield root
        return
    def error(ex):
        stats["errors"][type(ex).__name__] += 1
    for top, dirs, files in os.walk(root, onerror=error, followlinks=False):
        d = Path(top)
        parts = d.relative_to(root).parts
        dirs[:] = [n for n in dirs if n.lower() not in
                   {"node_modules", ".git", "tool-results", "plugins", "cache", "skills", "backups", "__pycache__"}]
        if auto:
            # Project folders are named after paths such as "my-auth-service". Only the file names matter here.
            dirs[:] = [n for n in dirs if (parts or n in ROOTS[runtime]) and not linked(d/n)]
            if runtime == "OpenClaw" and len(parts) >= 2:
                dirs[:] = [n for n in dirs if parts[2:3] == ("sessions",) or
                           len(parts) == 2 and n in ("sessions", "agent")]
        else:
            hidden = [n for n in dirs if restricted(d/n)]
            if hidden:
                stats["excluded"]["protected_or_linked_folders"] += len(hidden)
                dirs[:] = [n for n in dirs if n not in hidden]
        names = set(files)
        for name in files:
            p = d/name
            if (linked(p) if auto else restricted(p)) or auto and not expected(runtime, parts, name):
                continue
            if not p.is_file():  # Also a path that is too long for Windows.
                stats["errors"]["unreadable_file"] += 1
                continue
            plain = re.sub(r"\.(?:gz|zst|zstd)$", "", name, flags=re.I)
            if auto or is_log(name) or p.suffix.lower() in SQL | {".json"}:
                # Compression can leave the original in place for a moment.
                if plain == name or plain not in names:
                    yield p
            elif ".jsonl." in name:
                stats["excluded"]["archived_or_compressed_files"] += 1


def lane(path, runtime):
    """(Usage only, scope) of a file that holds no typed messages of its own."""
    if (path.name.startswith(("agent-", "subagent-")) or "subagents" in path.parts
            or runtime == "Kimi Code" and path.parent.parent.name == "agents" and path.parent.name != "main"):
        return True, "sub"
    return ("codex-home" in path.parts or ".jsonl.deleted." in path.name
            or runtime == "Claude Code" and path.parent.name == "transcripts"), None


def rows(path, stats, with_lines=False, skip=None):
    if path.suffix.lower() == ".json":
        with path.open("rb") as stream:
            content = json.load(stream)
        for row in content if isinstance(content, list) else [content]:
            yield (None, row) if with_lines else row
        return
    for n, line in lines(path, stats["errors"]):
        if not line.strip() or skip and skip(line):
            continue
        try:
            row = json.loads(line.decode("utf-8-sig"))
        except (ValueError, RecursionError):
            if line.endswith(b"\n"):
                stats["errors"]["invalid_json_line"] += 1
            else:
                stats["excluded"]["unfinished_line"] += 1  # The client may still be writing it.
            continue
        yield (n, row) if with_lines else row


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


def records(path, runtime, stats, blocked):
    ids = ("sessionId", "session_id", "threadId", "thread_id", "session", "conversation_id", "conversationId")
    times = ("timestamp", "ts", "created_at", "createdAt", "time", "create_time", "created_at_ms", "date")
    # A rotated or compressed copy keeps the session of the original.
    sid, project = re.split(r"\.(?:json|jsonl|ndjson)(?:\.|$)", path.name, maxsplit=1, flags=re.I)[0], ""
    if path.name in ("ui_messages.json", "events.jsonl"):
        sid = path.parent.name
    meter = stats["meter"]
    if runtime == "Antigravity CLI" and path.name == "transcript.jsonl":
        sid = path.parent.parent.parent.name
        meter.store = "s"  # The conversation database has the same calls.
    if runtime == "Kimi Code" and path.name == "wire.jsonl":
        sid = path.parent.name
        if path.parent.parent.name == "agents":
            sid = path.parent.parent.parent.name + ":" + sid
    def unpack(r, session, project, scope, quiet):
        """Count every call. Quote only what the person typed in a session of their own."""
        if not isinstance(r, dict):
            return
        typ = r.get("type")
        session = first(r, ids) or session
        project = r.get("cwd") or r.get("project") or project
        msg = obj(r.get("message")) or r
        scope = scope or scope_of(r)
        reason = automation_reason(r) if runtime == "OpenClaw" else None
        # OpenCode can run Claude Code. It passes the whole conversation and keeps the typed text itself.
        if not quiet and (reason or automated(r) or r.get("entrypoint") == "opencode"):
            stats["excluded"][reason or "machine_or_delegated"] += 1
            quiet = True
        for k in ("messages", "conversations", "sessions", "events", "turns", "chats"):
            if isinstance(r.get(k), list):
                for child in r[k]:
                    yield from unpack(child, first(r, ids) or r.get("id") or session, project, scope, quiet)
                return
        if isinstance(r.get("mapping"), dict):
            for node in r["mapping"].values():
                yield from unpack(obj(node).get("message"), first(r, ids) or r.get("id") or session, project, scope, quiet)
            return
        if typ in ("event_msg", "response_item"):
            msg = obj(r.get("payload"))
        if msg is not r:
            scope = scope or scope_of(msg)
            reason = automation_reason(msg) if runtime == "OpenClaw" else None
            if not quiet and (reason or automated(msg)):
                stats["excluded"][reason or "machine_or_delegated"] += 1
                quiet = True
        meter.observe(r, session, scope or (turn_scope(r) if runtime == "OpenClaw" else None))
        if quiet or runtime == "Codex" and meter.copied(session):
            return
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
    quiet, scope = lane(path, runtime)
    opened = False
    skip = CODEX_NOISE.match if runtime == "Codex" else no_usage if quiet and runtime == "Claude Code" else None
    for line, r in rows(path, stats, True, skip):
        if not isinstance(r, dict):
            continue
        if runtime == "OpenClaw" and path.name == "sessions.json" and path.parent.name == "sessions":
            for key, item in r.items():
                if not isinstance(item, dict) or not item.get("sessionId"):
                    continue
                meta = dict(item, sessionKey=key)
                reason = automation_reason(meta)
                if reason or automated(meta) or external(meta):
                    blocked[str(item["sessionId"])] = scope_of(meta) or ("auto" if reason else None)
            continue
        if r.get("type") in ("session_meta", "session"):
            # A Codex fork repeats the headers of its ancestors.
            if not (opened and runtime == "Codex"):
                opened = True
                meta = obj(r.get("payload")) or r
                sid = meta.get("id") or first(meta, ids) or sid
                project = meta.get("cwd") or project
                reason = runtime == "OpenClaw" and (automation_reason(meta) or automation_reason(r))
                if reason or automated(meta) or automated(r) or runtime == "OpenClaw" and external(meta):
                    scope = scope or scope_of(meta) or scope_of(r) or ("auto" if reason else None)
                    blocked[str(sid)] = scope
                    stats["excluded"]["machine_session"] += 1
                    quiet = True
            meter.observe(r, sid, scope)
            continue
        if runtime == "Gemini CLI" and r.get("sessionId"):
            sid = r["sessionId"]
        for row in unpack(r, sid, project, scope, quiet):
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
                    blocked[str(row[0])] = scope_of(record)
                if record.get("cwd"):
                    projects[str(row[0])] = record["cwd"]
        if any(r[1] == "thread_id" for r in db.execute("PRAGMA table_info(automation_runs)")):
            blocked.update({str(r[0]): "auto" for r in db.execute("SELECT thread_id FROM automation_runs")})
            cols.add("automation_runs")
        items = {r[1] for r in db.execute("PRAGMA table_info(thread_items)")}
        if {"thread_id", "created_at_ms", "item_json", "item_type"} <= items:
            turn_id = "turn_id" if "turn_id" in items else "NULL"
            sql = ("SELECT thread_id,created_at_ms,item_json," + turn_id +
                   " FROM thread_items WHERE item_type IN ('userMessage','user_message')")
            for sid, stamp_ms, raw, turn in db.execute(sql):
                if (born(turn) or born(sid) or 0) < (born(sid) or 0):
                    stats["excluded"]["inherited_by_fork"] += 1
                    continue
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


def hosted_claude(root):
    """Claude Desktop gives each local agent session a home of its own."""
    for top, dirs, _ in os.walk(root):
        if ".claude" in dirs:
            yield Path(top)/".claude"
        depth = len(Path(top).relative_to(root).parts)
        dirs[:] = [n for n in dirs if depth < 5 and not n.startswith(".") and n != "node_modules"]


def defaults():
    """Each assistant's folders on this machine: the current one, then moved, older and desktop copies."""
    h = Path.home()
    data = [h/"Library/Application Support", h/".config", Path(os.getenv("APPDATA") or h/"AppData/Roaming")]
    claws = [Path(os.getenv("OPENCLAW_STATE_DIR") or h/".openclaw"), h/".openclaw",
             h/".clawdbot", h/".moltbot", h/".moldbot"]
    gemini = Path(os.getenv("GEMINI_CLI_HOME") or h/".gemini")
    base = [("Claude Code", Path(os.getenv("CLAUDE_CONFIG_DIR") or h/".claude")),
            ("Codex", Path(os.getenv("CODEX_HOME") or h/".codex")),
            ("Kimi Code", h/".kimi"), ("Kimi Code", Path(os.getenv("KIMI_CODE_HOME") or h/".kimi-code")),
            ("Gemini CLI", gemini), ("Pi", Path(os.getenv("PI_CODING_AGENT_DIR") or h/".pi/agent")), ("OpenClaw", claws[0])]
    more = [("Claude Code", h/".claude"), ("Claude Code", h/".config/claude"),
            *(("Claude Code", p) for p in h.glob(".cc-mirror/*/config")),
            *(("Claude Code", p) for d in data for name in ("local-agent-mode-sessions", "claude-code-sessions")
              for p in hosted_claude(d/"Claude"/name)),
            ("Codex", h/".codex"), ("Pi", h/".pi/agent"), ("Gemini CLI", h/".gemini"), ("Gemini CLI", gemini/".gemini"),
            *(("Kimi Code", d/"kimi-desktop/daimon-share/daimon/runtime/kimi-code/home") for d in data),
            *(("OpenClaw", p) for p in claws[1:]),
            *(("Codex", p) for d in claws for p in d.glob("agents/*/agent/codex-home"))]
    found = []
    for i, (name, path) in enumerate(base + more):
        item = name, real(path)
        if item not in found and (i < len(base) or item[1].is_dir()):
            found.append(item)
    return found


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
    # Codex logs an attached picture as an empty element with its local path.
    body = re.sub(r"\[Image #\d+\]", "", re.sub(r"<image\b[^>]*>\s*</image>", "", body)).strip()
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
    if nested_file(path) or not auto and restricted(path) or path == Path.home() or not path.name:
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
        return list(source_files(runtime, path, stats))
    return sorted(paths(path, runtime, auto, stats),
                  key=lambda p: (p.suffix not in SQL, p.name == "history.jsonl"))


def _read_file(file, runtime, stats, blocked, projects):
    if runtime in SPECIAL or (runtime in ("Kiro", "Antigravity CLI") and file.suffix.lower() in SQL):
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
        yield from records(file, runtime, stats, blocked)


def scan(task):
    """Read one file in any process. Decisions that depend on other files wait for gather()."""
    file, runtime, year, zone, cutoff, mark = task
    meter = Meter(runtime, stamp, year, zone, cutoff)
    excluded, errors = collections.Counter(), collections.Counter()
    blocked, projects, found = {}, {}, []
    if nested_file(file):
        errors["unauthorized_or_link"] += 1
    else:
        stats = {"excluded": excluded, "errors": errors, "meter": meter}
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
                found.append([moment.isoformat(), str(row.get("session") or file.stem), body, row.get("project"),
                              row.get("line"), row.get("_legacy_path")])
        except INVALID + (ImportError, KeyError) as ex:
            errors[type(ex).__name__] += 1
    calls = meter.calls
    if not found and not calls:
        excluded["sources_no_matching_inputs"] += 1
    # Future timestamps become valid later. Never cache a file that changed while it was read.
    keep = (mark and not errors and not meter.skips["future"] and not excluded["after_cutoff"]
            and not excluded["missing_or_invalid_date"] and source_id(file) == mark)
    return dict(stat=mark if keep else None, rows=found, calls=calls, excluded=excluded, errors=errors,
                skips=meter.skips, blocked=blocked, projects=projects)


def _workers(tasks, requested):
    if requested:
        return max(1, min(requested, len(tasks)))
    # Starting interpreters can be slower than scanning a few small exports.
    if len(tasks) < 2:
        return 1
    if len(tasks) < 64:
        try:
            if sum(task[0].stat().st_size for task in tasks) < 2**21:
                return 1
        except OSError:
            return 1
    return min(len(tasks), os.cpu_count() or 1, 4)


def _size(task):
    try:
        return task[0].stat().st_size
    except OSError:
        return 0


def _scan_all(tasks, jobs):
    """Large files first, so that no worker is left alone with one at the end."""
    order = sorted(range(len(tasks)), key=lambda i: -_size(tasks[i]))
    if jobs > 1:
        from concurrent.futures import ProcessPoolExecutor
        from concurrent.futures.process import BrokenProcessPool
        try:
            with ProcessPoolExecutor(max_workers=jobs) as pool:
                return dict(zip(order, pool.map(scan, [tasks[i] for i in order]))), jobs
        except (BrokenProcessPool, PermissionError, NotImplementedError):
            pass
    return {i: scan(tasks[i]) for i in order}, 1


def gather(args, zone, sources, origins=None, usage=None):
    cutoff = dt.datetime.now(dt.timezone.utc)
    root = getattr(args, "cache", None)
    if root:
        root = private_directory(root, nested_file)
    version = signature(args.year, args.tz) if root else None
    caches, batches, tasks = {}, [], []
    for label, path in sources:
        runtime = canon(label)
        stats = dict(runtime=runtime, files=0, accepted=0, excluded=collections.Counter(),
                     errors=collections.Counter(), usage_skipped=collections.Counter())
        try:
            files = _source_files(path, runtime, not args.source, stats)
        except INVALID + (ImportError, KeyError) as ex:
            stats["errors"][type(ex).__name__] += 1
            files = []
        stats["files"] = len(files)
        if root and runtime not in caches:
            caches[runtime] = HistoryCache(root, args.device, runtime, version)
        batch = []
        for file in files:
            mark = source_id(file) if root and not nested_file(file) else None
            saved = caches[runtime].previous.get(str(file)) if mark else None
            if saved and saved["stat"] == mark and all(
                    dt.datetime.fromisoformat(row[0]) <= cutoff for row in saved["rows"]):
                batch.append((file, saved, None))
            else:
                batch.append((file, None, len(tasks)))
                tasks.append((file, runtime, args.year, zone, cutoff, mark))
        batches.append((path, stats, batch))
    jobs = _workers(tasks, getattr(args, "jobs", None))
    scanned, jobs = _scan_all(tasks, jobs)
    totals = dict(hits=sum(len(batch) for _, _, batch in batches) - len(tasks), reads=len(tasks))

    # A database or session registry can block an entire session in another file.
    # Resolve these relationships only after every file has been read.
    blocked, projects = collections.defaultdict(dict), collections.defaultdict(dict)
    for _, stats, batch in batches:
        for i, (file, saved, task) in enumerate(batch):
            found = saved or scanned[task]
            batch[i] = file, found
            blocked[stats["runtime"]].update(found["blocked"])
            projects[stats["runtime"]].update(found["projects"])
    result = []
    for path, stats, batch in batches:
        runtime = stats["runtime"]
        calls, unread = [], [str(path)] if set(stats["errors"]) - {"missing"} else []
        for file, found in batch:
            stats["excluded"].update(found["excluded"])
            stats["errors"].update(found["errors"])
            stats["usage_skipped"].update(found["skips"])
            if set(found["errors"]) - {"unsupported_sqlite"}:
                unread.append(str(file))
            for sid, call in found["calls"]:
                scope = blocked[runtime].get(sid)
                if scope and not (isinstance(call[-1], dict) and call[-1].get("scope")):
                    extra = call[-1] if isinstance(call[-1], dict) else {}
                    call = [v for v in call if not isinstance(v, dict)] + [dict(extra, scope=scope)]
                calls.append(call)
            reuse = found["stat"]
            for when, sid, body, project, line, legacy in found["rows"]:
                if sid in blocked[runtime]:
                    stats["excluded"]["machine_session"] += 1
                    reuse = None
                    continue
                result.append((dt.datetime.fromisoformat(when), runtime, sid, body,
                               project or projects[runtime].get(sid) or "", stats, str(file), line, legacy))
            if root and reuse:
                caches[runtime].current[str(file)] = found
        saved = path.expanduser()/"stats-cache.json"
        if runtime == "Claude Code" and saved.is_file() and not nested_file(saved.absolute()):
            try:
                extra, stats["daily_totals"] = recover(saved.parent, calls, args.year, zone, cutoff, args.device)
                calls += extra
            except INVALID + (KeyError, AttributeError):
                stats["errors"]["unreadable_daily_totals"] += 1
        stats["usage_records"] = len(calls)
        stats["unread_files"] = len(unread)
        if usage is not None and runtime in SOURCES:
            usage.extend(calls)
            usage.extend({"unread": digest([args.device, name])} for name in unread)
    for cache in caches.values():
        cache.save()
    stats_list = [stats for _, stats, _ in batches]
    events, seen = [], {}
    # Only report aggregate hints. Repetition alone is never proof of automation.
    repeats = {}
    for moment, rt, sid, body, project, stat, file, line, legacy in sorted(result, key=lambda e:e[0]):
        uid = hashlib.sha256((rt + "\0" + sid).encode()).hexdigest()[:24]
        key = (uid, "".join(body.split()))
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
    if usage is not None:
        # The Tokscale cache covers every assistant. A chosen --source must not reveal the others.
        coverage["usage"] = describe(usage, events, args.year, zone, cutoff, not args.source)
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
                sources.extend((label, real(path)) for label, path in workbuddy.defaults())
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
