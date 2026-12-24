"""Local read-only adapters for collector. Nothing in this module needs the network."""
import collections
import csv
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from contextlib import closing

import agent_stores
from logs import is_log, lines, linked as _link
from usage_sources import scope_of

_NAMES = {"kiro": "Kiro", "workbuddy": "WorkBuddy", "codebuddy": "CodeBuddy", "github copilot": "GitHub Copilot",
          "kilo cli": "Kilo CLI", "mimo code": "MiMo Code", "opencode": "OpenCode", "cursor": "Cursor", "qoder": "Qoder",
          "hermes": "Hermes", "deepseek harness": "DeepSeek Harness", "antigravity cli": "Antigravity CLI"}


def _protected(p):
    return bool(re.search(
        r"(^|[-_.])(auth|oauth|credentials?|secrets?|passwords?|keys?|cookies?|tokens?|"
        r"settings|config|env|keychain|ssh|gnupg|wallets?)([-_.]|$)", p.name, re.I))


def _count(stats, group, name):
    if stats is not None:
        items = stats.setdefault(group, {})
        items[name] = items.get(name, 0) + 1


def _editors(home, config):
    """Extension storage of every VS Code build: stable, Insiders, forks, remote servers and portable copies."""
    for app in ("Code", "Code - Insiders", "Code - Exploration", "VSCodium", "VSCodium - Insiders", "Cursor",
                "Windsurf", "Trae", "Trae CN", "Kiro", "Qoder", "Antigravity"):
        yield config / app / "User/globalStorage"
    for server in ("vscode-server", "vscode-server-insiders", "vscode-remote", "vscodium-server", "cursor-server",
                   "windsurf-server", "trae-server"):
        yield home / ("." + server) / "data/User/globalStorage"
    portable = [Path(os.getenv("VSCODE_PORTABLE") or home / ".vscode-portable")]
    code = shutil.which("code")
    if code:
        folder = Path(code).resolve().parent
        portable += [folder / "data", folder.parent / "data"]
    if sys.platform != "darwin":  # macOS would ask for access to Documents and Downloads.
        try:
            portable += sorted(home.glob("*/data"))
        except OSError:
            pass
    for data in portable:
        yield data / "user-data/User/globalStorage"


def _open(p):
    if any(_link(p.with_name(p.name + ext)) for ext in ("-wal", "-shm", "-journal")):
        raise ValueError("Linked database companion")
    db = sqlite3.connect(p.as_uri() + "?mode=ro", uri=True, timeout=3)
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    return db


def _channels(folder, name):
    """Every release channel keeps a database of its own."""
    return sorted(p for p in folder.glob(name + "*.db") if re.fullmatch(name + r"(?:-[\w.-]+)?\.db", p.name))


def _opencode(folder):
    """The databases, and the older single files unless every message has moved. That move can be cut short."""
    found, moved = _channels(folder, "opencode"), set()
    for p in found:
        try:
            with closing(_open(p)) as db:
                moved.update(r[0] for r in db.execute("SELECT id FROM message"))
        except (sqlite3.Error, ValueError):
            pass
    old = folder / "storage"
    return found + ([] if all(f.stem in moved for f in old.glob("message/*/msg_*.json")) else [old])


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
    copilot = Path(os.getenv("COPILOT_HOME") or home / ".copilot")
    gemini = [Path(os.getenv("GEMINI_CLI_HOME") or home / ".gemini"), home / ".gemini"]
    hermes = [Path(os.getenv("HERMES_HOME") or home / ".hermes")]
    if not os.getenv("HERMES_HOME"):
        hermes += [Path(p) / "hermes" for p in (os.getenv("LOCALAPPDATA"), home / "AppData/Local") if p]
    chosen = os.getenv("OPENCODE_DB")
    choices = [
        ("WorkBuddy", home / ".workbuddy/projects"),
        ("WorkBuddy", home / ".workbuddy-ai/projects"),
        ("WorkBuddy", home / ".workbuddy/workbuddy.db"),
        ("WorkBuddy", home / ".workbuddy-ai/workbuddy.db"),
        *(("MiMo Code", p) for p in _channels(xdg / "mimocode", "mimocode")),
        ("CodeBuddy", home / ".codebuddy/projects"),
        ("Qoder", Path(os.getenv("QODER_CONFIG_DIR") or home / ".qoder") / "projects"),
        ("Qoder", Path(os.getenv("QODERCN_CONFIG_DIR") or home / ".qoder-cn") / "projects"),
        ("GitHub Copilot", copilot / "session-store.db"),
        ("GitHub Copilot", copilot / "session-state"),
        ("GitHub Copilot", copilot / "otel"),
        ("Kilo CLI", xdg / "kilo/kilo.db"),
        ("Qwen Code", home / ".qwen/projects"),
        ("Junie", home / ".junie/sessions"),
        ("Kiro", home / ".kiro/sessions/cli"),
        ("Kiro", (config if sys.platform == "darwin" else xdg) / "kiro-cli/data.sqlite3"),
        ("Command Code", home / ".commandcode/projects"),
        ("Amp", xdg / "amp/threads"),
        ("DeepSeek Harness", Path(os.getenv("DSH_HOME") or home / ".dsh") / "sessions"),
        ("Cursor", config / "Cursor/User/globalStorage/state.vscdb"),
        # Token counts of the Cursor account that Tokscale already downloaded.
        ("Cursor", Path(os.getenv("TOKSCALE_CONFIG_DIR") or home / ".config/tokscale") / "cursor-cache"),
        *(("OpenCode", p) for p in _opencode(op) + ([op / chosen] if chosen else [])),
    ]
    for root in gemini:
        for app in ("antigravity-cli", "antigravity", "antigravity-insiders", "antigravity-acp"):
            choices.append(("Antigravity CLI", root / app))
    for root in hermes:
        choices.append(("Hermes", root / "state.db"))
        choices += [("Hermes", p) for p in sorted(root.glob("profiles/*/state.db"))]
    otel, cline_data = os.getenv("COPILOT_OTEL_FILE_EXPORTER_PATH"), os.getenv("CLINE_DATA_DIR")
    if otel:
        choices.append(("GitHub Copilot", Path(otel)))
    for base in _editors(home, config):
        for label, extension in (("Cline", "saoudrizwan.claude-dev"), ("Roo Code", "rooveterinaryinc.roo-cline"),
                                 ("Kilo Code", "kilocode.kilo-code")):
            choices.append((label, base / extension / "tasks"))
    cline = [os.getenv("CLINE_SESSION_DATA_DIR"), cline_data and Path(cline_data) / "sessions",
             Path(os.getenv("CLINE_DIR") or home / ".cline") / "data/sessions", home / ".cline/data/sessions"]
    choices += [("Cline", Path(p)) for p in cline if p]
    return [item for i, item in enumerate(choices) if item[1].exists() and item not in choices[:i]]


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


def _measure(stats, row, sid, scope=None):
    if stats and "meter" in stats and isinstance(row, dict):
        stats["meter"].observe(row, row.get("sessionId") or row.get("session_id") or sid, scope or scope_of(row))


def _rows(name, obj, sid, stats, scope=None):
    if name == "Cursor" and isinstance(obj, dict) and "usageEventsDisplay" in obj:
        obj = obj["usageEventsDisplay"]
    project = ""
    if isinstance(obj, dict) and isinstance(obj.get("messages"), list):
        info = obj.get("info") if isinstance(obj.get("info"), dict) else obj
        if info.get("parentID") or obj.get("isSidechain"):
            scope = "sub"
        sid = info.get("sessionId") or info.get("id") or sid
        project = info.get("directory") or info.get("cwd") or info.get("project")
        obj = obj["messages"]
    for row in obj if isinstance(obj, list) else [obj]:
        if isinstance(row, dict):
            _measure(stats, row, sid, scope)
            event = None if scope else _event(name, row, sid, project, stats=stats)
            if event:
                yield event


def _json_file(name, p, stats):
    # Prompts in these files were written by another agent.
    scope = "sub" if "subagents" in p.parts or p.name.startswith(("agent-", "subagent-")) else None
    if p.suffix.lower() == ".json":
        yield from _rows(name, json.loads(p.read_bytes()), p.stem, stats, scope)
        return
    sid = re.split(r"\.(?:jsonl|ndjson)(?:\.|$)", p.name, maxsplit=1, flags=re.I)[0]
    for n, line in lines(p, (stats or {}).get("errors", collections.Counter())):
        raw = _object(line)
        if raw is None and line.strip():
            _count(stats, "errors" if line.endswith(b"\n") else "excluded",
                   "invalid_json_line" if line.endswith(b"\n") else "unfinished_line")
        for event in _rows(name, raw, sid, stats, scope):
            yield dict(event, line=n)


def _opencode_db(db, stats, name="OpenCode"):
    # Only user text parts are retained. Child sessions belong to delegated agents and only count tokens.
    def columns(table):
        return {r[1] for r in db.execute(f"PRAGMA table_info({table})")}

    # Version 2 copies the older messages into a second table under the same ids.
    layouts = [(table, session) for table, session in (
        ("message", "session"), ("session_message", "session_v2" if columns("session_v2") else "session")) if columns(table)]
    if not layouts:
        raise ValueError("Unsupported message store")
    known, typed = set(), {}
    for table, session in layouts:
        found, newer = columns(session), table == "session_message"
        join = f"LEFT JOIN {session} s ON s.id=m.session_id" if "id" in found else ""
        parent = "s.parent_id" if join and "parent_id" in found else "NULL"
        folder = "s.directory" if join and "directory" in found else "NULL"
        kind, only = ("m.type", "WHERE m.type IN ('user','assistant','compaction')") if newer else ("NULL", "")
        for mid, sid, stamp, data, directory, parent_id, role in db.execute(
                f"SELECT m.id,m.session_id,m.time_created,m.data,{folder},{parent},{kind} FROM {table} m {join} {only}"):
            meta = _object(data)
            if not isinstance(meta, dict):
                continue
            if newer:
                model = meta.get("model") if isinstance(meta.get("model"), dict) else {}
                meta = dict(meta, role="user" if role == "user" else "assistant", model=None,
                            modelID=model.get("id"), providerID=model.get("providerID"))
            if meta.get("role") == "assistant":
                _measure(stats, dict(meta, id=mid, timestamp=stamp), sid, "sub" if parent_id else None)
            if meta.get("role") != "user" or parent_id or mid in known:
                continue
            known.add(mid)
            parts = [dict(type="text", text=meta.get("text"))] if newer else [_object(r[0]) for r in db.execute(
                "SELECT data FROM part WHERE message_id=? ORDER BY id", (mid,))]
            event = _event(name, {"info": meta, "parts": parts}, sid, directory, stamp, stats)
            if event:
                # A fork repeats earlier messages with their own time. Ids ascend, so the lowest is the original.
                key = event["ts"], event["text"]
                typed[key] = min(typed.get(key, (mid, event)), (mid, event), key=lambda item: item[0])
    for _, event in typed.values():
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
        info = [_object(f.read_bytes()) for f in root.glob("session/*/" + s.name + ".json") if not _link(f)]
        scope = "sub" if any(isinstance(x, dict) and x.get("parentID") for x in info) else None
        for f in s.glob("*.json"):
            if _link(f) or not f.is_file() or not re.fullmatch(r"msg_[A-Za-z0-9_-]+", f.stem):
                continue
            meta = _object(f.read_bytes())
            if isinstance(meta, dict) and meta.get("role") == "assistant":
                _measure(stats, dict(meta, id=f.stem), s.name, scope)
            if not isinstance(meta, dict) or meta.get("role") != "user" or scope:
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


def _tree(folder, stats):
    """Project folders nest, and are named after paths. Do not follow links or enter tool output."""
    def error(ex):
        _count(stats, "errors", type(ex).__name__)
    for top, dirs, names in os.walk(folder, onerror=error):
        dirs[:] = sorted(n for n in dirs if n not in ("tool-results", "node_modules", ".git") and not _link(Path(top, n)))
        yield from (Path(top, n) for n in sorted(names))


def source_files(label, path, stats=None):
    """Read a selected file or a native root. No recursive export discovery."""
    name = _NAMES[label.lower()]
    p = Path(path).expanduser().absolute()
    if _link(p) or _link(p.parent) or _protected(p) or not p.exists():
        raise ValueError("Missing or linked history source")
    if p.is_dir():
        if name == "OpenCode":
            found = [p] if (p / "message").is_dir() else _opencode(p)
            if found:
                yield from found
                return
        if name == "WorkBuddy" and p.name in (".workbuddy", ".workbuddy-ai"):
            yield from source_files(name, p / "projects", stats)
            return
        if name == "Cursor":
            found = {f.name: f for f in p.iterdir() if re.fullmatch(r"usage(?:\..+)?\.(?:json|csv)", f.name)
                     and not f.name.startswith("usage.backup") and not _link(f) and f.is_file()}
            yield from (f for n, f in sorted(found.items()) if n.endswith(".json") or n[:-3] + "json" not in found)
            return
        nested = name in ("GitHub Copilot", "DeepSeek Harness") or "projects" in (p.name, p.parent.name)
        for entry in _tree(p, stats) if nested else sorted(p.iterdir()):
            if _link(entry) or _protected(entry) or entry.name.startswith(".") or not entry.is_file():
                continue
            if not is_log(entry.name) or entry.name.endswith(".file-rollback.ndjson"):
                continue
            if name == "DeepSeek Harness" and not re.match(r"session(?:\.v\d+)?\.jsonl", entry.name):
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
    elif name in ("GitHub Copilot", "DeepSeek Harness") and is_log(p.name):
        if stats and "meter" in stats:
            read = agent_stores.copilot if name == "GitHub Copilot" else agent_stores.dsh
            read(p, stats["errors"], stats["meter"])
    elif p.suffix.lower() == ".json" or is_log(p.name):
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
    elif p.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".vscdb"} and name not in ("CodeBuddy", "Qoder", "DeepSeek Harness"):
        with closing(_open(p)) as db:
            if name in ("Hermes", "Antigravity CLI"):
                if stats and "meter" in stats:
                    if name == "Hermes":
                        agent_stores.hermes(db, stats["meter"])
                    else:
                        agent_stores.antigravity(db, p.stem, stats["meter"])
            elif name == "Kiro":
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
                keys.extend(k for k in ("cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "model", "model_name",
                                        "token_details_json") if k in columns)
                for row in db.execute("SELECT " + ",".join(keys) + " FROM assistant_usage_events"):
                    row = dict(row)
                    if agent_stores.itemized(_object(row.pop("token_details_json", None)), row["output_tokens"]):
                        row["reasoning_tokens"] = 0
                    _measure(stats, row, row["session_id"])
            elif name == "Cursor":
                yield from _cursor_db(db, stats)
            else:
                yield from _opencode_db(db, stats, name)
    else:
        raise ValueError("Expected JSON(L) export or supported native database")
