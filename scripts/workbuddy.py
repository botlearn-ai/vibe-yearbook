"""Local read-only adapters for collector. Nothing in this module needs the network."""
import csv
import datetime as dt
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from contextlib import closing

_NAMES = {"kiro": "Kiro", "workbuddy": "WorkBuddy", "codebuddy": "CodeBuddy", "github copilot": "GitHub Copilot",
          "kilo cli": "Kilo CLI", "mimo code": "MiMo Code", "opencode": "OpenCode", "cursor": "Cursor", "qoder": "Qoder"}


def _link(p):
    return p.is_symlink() or getattr(p, "is_junction", lambda: False)()


def _protected(p):
    return bool(re.search(
        r"(^|[-_.])(auth|oauth|credentials?|secrets?|passwords?|keys?|cookies?|tokens?|"
        r"settings|config|env|keychain|ssh|gnupg|wallets?)([-_.]|$)", p.name, re.I))


def _count(stats, group, name):
    if stats is not None:
        items = stats.setdefault(group, {})
        items[name] = items.get(name, 0) + 1


def defaults():
    home = Path.home()
    xdg = Path(os.getenv("XDG_DATA_HOME") or home / ".local/share")
    if sys.platform == "darwin":
        config = home / "Library/Application Support"
    elif os.name == "nt":
        config = Path(os.getenv("APPDATA") or home / "AppData/Roaming")
    else:
        config = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config")
    op = xdg / "opencode"
    # Modern OpenCode migrates storage into the database. Don't load it twice.
    choices = [
        ("WorkBuddy", home / ".workbuddy/projects"),
        ("WorkBuddy", home / ".workbuddy-ai/projects"),
        ("WorkBuddy", home / ".workbuddy/workbuddy.db"),
        ("WorkBuddy", home / ".workbuddy-ai/workbuddy.db"),
        ("MiMo Code", xdg / "mimocode/mimocode.db"),
        ("CodeBuddy", home / ".codebuddy/projects"),
        ("Qoder", Path(os.getenv("QODER_CONFIG_DIR") or home / ".qoder") / "projects"),
        ("Qoder", Path(os.getenv("QODERCN_CONFIG_DIR") or home / ".qoder-cn") / "projects"),
        ("GitHub Copilot", home / ".copilot/session-store.db"),
        ("Kilo CLI", xdg / "kilo/kilo.db"),
        ("Qwen Code", home / ".qwen/projects"),
        ("Junie", home / ".junie/sessions"),
        ("Kiro", home / ".kiro/sessions/cli"),
        ("Command Code", home / ".commandcode/projects"),
        ("Amp", xdg / "amp/threads"),
        ("Antigravity CLI", home / ".gemini/antigravity-cli/brain"),
        ("Antigravity CLI", home / ".gemini/antigravity/brain"),
        ("Cursor", config / "Cursor/User/globalStorage/state.vscdb"),
        ("OpenCode", op / ("opencode.db" if (op / "opencode.db").is_file() else "storage")),
    ]
    for base in (config / "Code/User/globalStorage", home / ".vscode-server/data/User/globalStorage"):
        for label, extension in (("Cline", "saoudrizwan.claude-dev"), ("Roo Code", "rooveterinaryinc.roo-cline"),
                                 ("Kilo Code", "kilocode.kilo-code")):
            choices.append((label, base / extension / "tasks"))
    choices.append(("Cline", home / ".cline/data/sessions"))
    kiro_db = (config if sys.platform == "darwin" else xdg) / "kiro-cli/data.sqlite3"
    if not (home / ".kiro/sessions/cli").is_dir():
        choices.append(("Kiro", kiro_db))
    return [(label, p) for label, p in choices if p.exists() and not _link(p)
            and not _link(p.parent)]


def _iso(v):
    # Do not assign the session or file modification date to individual messages.
    if isinstance(v, dict):
        v = v.get("created")
    try:
        if isinstance(v, str) and v.strip().isdigit():
            v = int(v)
        if isinstance(v, (float, int)) and not isinstance(v, bool):
            while v >= 10**11:
                if v == float("inf"):
                    return None
                v /= 1000
            when = dt.datetime.fromtimestamp(v, dt.timezone.utc)
        elif isinstance(v, str):
            v = re.sub(r"(T\d\d:\d\d:\d\d)\.(\d+)", lambda m: m[1] + "." + m[2][:6].ljust(6, "0"), v)
            when = dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
            if when.tzinfo is None:
                return None
        else:
            return None
        return when.isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def _text(value):
    if isinstance(value, str):
        return value.strip()
    if not isinstance(value, list):
        return ""
    return "\n".join(
        x["text"] for x in value if isinstance(x, dict)
        and x.get("type") in ("text", "input_text") and isinstance(x.get("text"), str)
        and not x.get("synthetic") and not x.get("ignored")
    ).strip()


def _event(name, record, session, folder="", stamp=None, stats=None):
    info = record.get("info")
    msg = info if isinstance(info, dict) and "role" in info else record
    if record.get("role") not in ("user", "human", None):
        return None
    role = msg.get("role") or msg.get("type")
    if str(role).lower() not in ("human", "user"):
        return None
    if msg.get("role") and msg.get("type") not in (None, "message", "user", "human", "user_message"):
        return None
    flags = ("isMeta", "isSidechain", "isAutomated", "isAutomation", "synthetic", "isSynthetic",
             "is_subagent", "isSubagent", "is_cron", "parentAgentId", "automationId", "scheduleId",
             "internal", "tool_call_id")
    sources = [msg.get(k) for k in ("source", "origin", "provenance", "threadSource", "kind")]
    if (any(msg.get(k) or record.get(k) for k in flags)
            or re.search(r"cron|sub[ _-]?agent|scheduled|automation|heartbeat|delegat|system", str(sources), re.I)):
        _count(stats, "excluded", "automated_or_delegated")
        return None
    provider = msg.get("providerData")
    if isinstance(provider, dict) and provider.get("startsNewUserRequest") is False:
        _count(stats, "excluded", "not_new_request")
        return None
    text = _text(record.get("parts", msg.get("content", msg.get("text"))))
    stamp = _iso(msg.get("timestamp") or msg.get("ts") or msg.get("createdAt")
                 or msg.get("created_at") or msg.get("created_at_ms") or msg.get("time") or msg.get("date") or stamp)
    sid = msg.get("sessionId") or msg.get("sessionID") or msg.get("session_id") or msg.get("session") or msg.get("conversation_id") or session
    if not text or not stamp or not isinstance(sid, (str, int)):
        _count(stats, "excluded", "no_timestamp" if not stamp else "no_text_or_session")
        return None
    project = msg.get("cwd") or msg.get("project") or msg.get("directory") or folder
    project = re.split(r"[/\\]", project.rstrip("/\\"))[-1] if isinstance(project, str) else ""
    return dict(ts=stamp, runtime=name, session=str(sid), project=project, text=text)


def _object(line):
    try:
        return json.loads(line)
    except (ValueError, TypeError, RecursionError):
        return None


def _measure(stats, row, sid):
    if not stats or "meter" not in stats or not isinstance(row, dict):
        return
    flags = ("isMeta", "isSidechain", "isAutomated", "isAutomation", "synthetic",
             "isSynthetic", "is_subagent", "isSubagent", "is_cron", "parentAgentId", "automationId")
    if not any(row.get(k) for k in flags):
        stats["meter"].observe(row, row.get("sessionId") or row.get("session_id") or sid)


def _rows(name, obj, sid, stats):
    if name == "Cursor" and isinstance(obj, dict) and "usageEventsDisplay" in obj:
        obj = obj["usageEventsDisplay"]
    project = ""
    if isinstance(obj, dict) and isinstance(obj.get("messages"), list):
        info = obj.get("info") if isinstance(obj.get("info"), dict) else obj
        if info.get("parentID") or obj.get("isSidechain"):
            return
        sid = info.get("sessionId") or info.get("id") or sid
        project = info.get("directory") or info.get("cwd") or info.get("project")
        obj = obj["messages"]
    for row in obj if isinstance(obj, list) else [obj]:
        if isinstance(row, dict):
            _measure(stats, row, sid)
            event = _event(name, row, sid, project, stats=stats)
            if event:
                yield event


def _json_file(name, p, stats):
    with p.open("rb") as f:
        if p.suffix.lower() == ".json":
            yield from _rows(name, json.load(f), p.stem, stats)
        else:
            for n, line in enumerate(f, 1):
                raw = _object(line)
                if raw is None and line.strip():
                    _count(stats, "errors", "invalid_json_line")
                for event in _rows(name, raw, p.stem, stats):
                    yield dict(event, line=n)


def _opencode_db(db, stats, name="OpenCode"):
    # Only user text parts are retained. Filter child sessions where metadata exists.
    session_cols = {r[1] for r in db.execute("PRAGMA table_info(session)")}
    join = "JOIN session s ON s.id=m.session_id" if "id" in session_cols else ""
    root = "WHERE s.parent_id IS NULL" if join and "parent_id" in session_cols else ""
    folder = "s.directory" if join and "directory" in session_cols else "NULL"
    sql = f"""SELECT m.id,m.session_id,m.time_created,m.data,{folder}
              FROM message m {join} {root}"""
    for mid, sid, stamp, data, directory in db.execute(sql):
        meta = _object(data)
        if isinstance(meta, dict) and meta.get("role") == "assistant":
            _measure(stats, dict(meta, id=mid, timestamp=stamp), sid)
        if not isinstance(meta, dict) or meta.get("role") != "user":
            continue
        parts = [_object(r[0]) for r in db.execute(
            "SELECT data FROM part WHERE message_id=? ORDER BY id", (mid,))]
        event = _event(name, {"info": meta, "parts": parts}, sid, directory, stamp, stats)
        if event:
            yield event


def _cursor_db(db, stats):
    # The identifier is bubbleId:<composer>:<bubble>. Older bubbles lack a clock.
    for key, data in db.execute("SELECT key,value FROM cursorDiskKV WHERE key GLOB 'bubbleId:*:*'"):
        b = _object(data)
        if not isinstance(b, dict) or b.get("type") != 1 or b.get("isAgenticToolCall"):
            continue
        row = dict(role="user", text=b.get("text"), createdAt=b.get("createdAt"))
        event = _event("Cursor", row, key.split(":", 2)[1], stats=stats)
        if event:
            yield event


def _legacy(root, stats):
    messages, parts = root / "message", root / "part"
    if _link(messages) or _link(parts) or not parts.is_dir():
        return
    for s in messages.iterdir():
        if _link(s) or _protected(s) or not s.is_dir():
            continue
        for f in s.glob("*.json"):
            if _link(f) or not f.is_file() or not re.fullmatch(r"msg_[A-Za-z0-9_-]+", f.stem):
                continue
            meta = _object(f.read_bytes())
            if isinstance(meta, dict) and meta.get("role") == "assistant":
                _measure(stats, dict(meta, id=f.stem), s.name)
            if not isinstance(meta, dict) or meta.get("role") != "user":
                continue
            # Only derive paths from actual local filenames, never from values in JSON.
            pp = parts / f.stem
            if _link(pp) or not pp.is_dir():
                continue
            blocks = [_object(z.read_bytes()) for z in sorted(pp.glob("*.json"))
                      if not _link(z) and not _protected(z) and z.is_file()]
            event = _event("OpenCode", {"info": meta, "parts": blocks}, s.name, stats=stats)
            if event:
                yield dict(event, _legacy_path=str(f))


def source_files(label, path):
    """Read a selected file or a native root. No recursive export discovery."""
    name = _NAMES[label.lower()]
    p = Path(path).expanduser().absolute()
    if _link(p) or _link(p.parent) or _protected(p) or not p.exists():
        raise ValueError("Missing or linked history source")
    if p.is_dir():
        if name == "OpenCode":
            if (p / "opencode.db").is_file():
                yield from source_files(name, p / "opencode.db")
                return
            if (p / "message").is_dir():
                yield p
                return
        if name == "WorkBuddy" and p.name in (".workbuddy", ".workbuddy-ai"):
            yield from source_files(name, p / "projects")
            return
        for entry in p.iterdir():
            if _link(entry) or _protected(entry) or entry.name.startswith((".", "agent-", "subagent-")):
                continue
            if name in ("WorkBuddy", "CodeBuddy", "Qoder") and p.name == "projects" and entry.is_dir():
                if entry.name not in ("subagents", "tool-results"):
                    yield from source_files(name, entry)
            elif entry.suffix.lower() in {".jsonl", ".ndjson"} and entry.is_file():
                if entry.name.endswith(".file-rollback.ndjson"):
                    continue
                yield entry
        return
    if not p.is_file():
        raise ValueError("Expected a regular file")
    yield p


def read_source(label, path, stats=None):
    for p in source_files(label, path):
        for event in read_file(label, p, stats):
            event.pop("line", None)
            event.pop("_legacy_path", None)
            yield event


def read_file(label, p, stats):
    name = _NAMES[label.lower()]
    if name == "OpenCode" and p.is_dir():
        yield from _legacy(p, stats)
    elif p.suffix.lower() in {".json", ".jsonl", ".ndjson"}:
        yield from _json_file(name, p, stats)
    elif name in ("WorkBuddy", "CodeBuddy") and p.suffix.lower() == ".log":
        marker = "Agent execution successful with usage:"
        with p.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                if marker not in line or "[AgentReporter]" not in line:
                    continue
                header, _, payload = line.partition(marker)
                parts = re.findall(r"\[([^\]]+)\]", header)
                if len(parts) < 3 or "AgentReporter" not in parts[:-1]:
                    continue
                try:
                    when = dt.datetime.strptime(parts[0].split(".")[0], "%Y/%m/%d %H:%M:%S")
                except ValueError:
                    continue
                agent = parts[parts.index("AgentReporter") + 1]
                _measure(stats, dict(timestamp=when.isoformat(), role="assistant",
                                     usage=_object(payload), id=[agent, when.isoformat()]), agent)
    elif name == "Cursor" and p.suffix.lower() == ".csv":
        with p.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not {"Date", "Total Tokens"} <= set(reader.fieldnames or []):
                raise ValueError("Unsupported Cursor usage CSV")
            for row in reader:
                _measure(stats, dict(timestamp=row["Date"], model=row.get("Model"),
                                     tokenUsage=dict(inputTokens=row["Total Tokens"])), p.stem)
    elif name in ("Cursor", "OpenCode", "Kilo CLI", "MiMo Code", "GitHub Copilot", "WorkBuddy", "Kiro") and p.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".vscdb"}:
        if any(_link(p.with_name(p.name + ext)) for ext in ("-wal", "-shm", "-journal")):
            raise ValueError("Linked database companion")
        with closing(sqlite3.connect(p.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            if name == "Kiro":
                for sid, raw in db.execute("SELECT conversation_id, value FROM conversations_v2"):
                    session = _object(raw)
                    if not isinstance(session, dict) or not isinstance(session.get("history"), list):
                        continue
                    for i, entry in enumerate(session["history"]):
                        if isinstance(entry, dict) and isinstance(entry.get("request_metadata"), dict):
                            _measure(stats, dict(entry["request_metadata"], id=[sid,i]), sid)
            elif name == "WorkBuddy":
                if stats and "meter" in stats:
                    for sid, n, stamp in db.execute("SELECT session_id, used, updated_at FROM session_usage"):
                        if sid and stamp:
                            stats["meter"].workbuddy_summary(sid, stamp, n)
            elif name == "GitHub Copilot":
                db.row_factory = sqlite3.Row
                columns = {r[1] for r in db.execute("PRAGMA table_info(assistant_usage_events)")}
                keys = ["id", "session_id", "created_at", "input_tokens", "output_tokens"]
                if not set(keys) <= columns:
                    raise ValueError("Unsupported Copilot session store")
                keys.extend(k for k in ("cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "model", "model_name") if k in columns)
                for row in db.execute("SELECT " + ",".join(keys) + " FROM assistant_usage_events"):
                    _measure(stats, dict(row), row["session_id"])
            elif name == "Cursor":
                yield from _cursor_db(db, stats)
            else:
                yield from _opencode_db(db, stats, name)
    else:
        raise ValueError("Expected JSON(L) export or supported native database")
