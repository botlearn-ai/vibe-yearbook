"""Read local OpenClaw Gateway session windows; do not migrate or restore a store.

Schema: https://github.com/openclaw/openclaw/blob/82ee774ff5e24a4e1056d19171dc3e64e12a3687/src/state/postgres-schema.generated/sqlite-agent-catalogs.json
"""
import datetime as dt
import io
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

try:
    from compression import zstd  # Python 3.14+
except ImportError:
    zstd = None


class PartialOpenClawHistory(ValueError):
    """The store also contained unsupported, archived or corrupt events."""


def _when(t):
    if isinstance(t, str) and not t.isdigit():
        stamp = dt.datetime.fromisoformat(t.replace("Z", "+00:00"))
        if stamp.utcoffset() is None:
            raise ValueError("missing timestamp offset")
    else:
        n = float(t)
        stamp = dt.datetime.fromtimestamp(n / 1000 if n > 100000000000 else n, dt.timezone.utc)
    return stamp.isoformat()


def _personal(row):
    key = str(row["session_key"] or "").casefold()
    if not key or re.search(r"(^|:)(cron|subagent|group|channel|thread|dm|direct|acp|hook|"
                           r"heartbeat|webhook|telegram|discord|whatsapp|slack)(:|$)", key):
        return False
    for k in ("spawned_by", "parent_session_key", "acp_owned", "plugin_owner_id", "hook_external_content_source"):
        if k in row.keys() and row[k]:
            return False
    for k, allowed in (("channel", {"webchat", "internal", "cli", "tui", "control-ui"}),
                       ("chat_type", {"direct"}), ("session_scope", {"conversation", "shared-main"})):
        if k in row.keys() and row[k] and str(row[k]).lower() not in allowed:
            return False
    return True


def _extract(raw, created_at, sid):
    event = json.loads(raw)
    if not isinstance(event, dict) or event.get("type") != "message":
        return
    msg = event.get("message")
    if not isinstance(msg, dict) or msg.get("role") != "user":
        return
    if any(r.get(k) for r in (event, msg) for k in ("sender", "senderId", "sender_id", "groupId",
           "isGroup", "isSynthetic", "isMeta", "internal", "isAutomated", "isHeartbeat", "isCron")):
        return
    sources = [obj.get(k) for obj in (event, msg) for k in ("provenance", "origin", "source", "kind")]
    if re.search(r"inter.session|heartbeat|cron|system|subagent|automation|delegated|external|channel", str(sources), re.I):
        return
    text = msg.get("content")
    if isinstance(text, list):
        text = "\n".join(x["text"] for x in text if isinstance(x, dict)
                         and x.get("type") in ("text", "input_text") and isinstance(x.get("text"), str))
    if not isinstance(text, str) or not text.strip() or re.search(
            r"(?im)^\s*(?:\[(?:cron[:\s]|subagent|system|heartbeat|telegram|whatsapp|discord|slack|"
            r"signal|feishu|imessage|matrix)|read heartbeat\.md|(?:sender|conversation info|forwarded "
            r"message context|inbound context)\s*\(untrusted metadata\))", text):
        return
    return {"ts": _when(event.get("timestamp") or msg.get("timestamp") or created_at),
            "runtime": "OpenClaw", "session": sid, "project": "", "text": text.strip()}


def read_db(path):
    """Yield readable personal events. Report partial coverage after the valid rows."""
    p = Path(path)
    if p.is_symlink() or not p.is_file():
        raise ValueError("Expected a regular OpenClaw database")
    with closing(sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.row_factory = sqlite3.Row
        if db.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN "
                      "('session_windows','transcript_events')").fetchone()[0] != 2:
            raise ValueError("Unknown OpenClaw database layout")
        windows = {r[1] for r in db.execute("PRAGMA table_info(session_windows)")}
        events = {r[1] for r in db.execute("PRAGMA table_info(transcript_events)")}
        if not {"session_id", "session_key"} <= windows or not {"session_id", "event_json", "created_at"} <= events:
            raise ValueError("Unsupported OpenClaw transcript format")
        fields = ["session_id", "session_key", "session_scope", "chat_type", "channel", "acp_owned",
                  "parent_session_key", "spawned_by", "hook_external_content_source", "plugin_owner_id"]
        rows = db.execute("SELECT " + ",".join(k for k in fields if k in windows) + " FROM session_windows")
        eligible = [r["session_id"] for r in rows if _personal(r)]
        compressed = "event_zstd" if "event_zstd" in events else "NULL"
        sql = "SELECT event_json, created_at, " + compressed + " FROM transcript_events WHERE session_id=?"
        if "message_role" in events:
            sql += " AND (message_role IS NULL OR message_role='user')"
        partial = False
        for sid in eligible:
            for raw, created, blob in db.execute(sql, (sid,)):
                if raw is None:
                    if not blob or zstd is None:
                        partial = True
                        continue
                    try:
                        with zstd.open(io.BytesIO(blob), "rb") as f:
                            raw = f.read(4194305)
                        if len(raw) > 4194304:
                            raise ValueError("Oversize transcript event")
                    except (zstd.ZstdError, EOFError, ValueError, OSError):
                        partial = True
                        continue
                try:
                    event = _extract(raw, created, sid)
                except (TypeError, ValueError, RecursionError, OverflowError, OSError):
                    partial = True
                    continue
                if event:
                    yield event
        if partial:
            raise PartialOpenClawHistory("Some events were archived, invalid or required Python 3.14 zstd")
