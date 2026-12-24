"""Read local OpenClaw Gateway session windows; do not migrate or restore a store.

Schema: https://github.com/openclaw/openclaw/blob/82ee774ff5e24a4e1056d19171dc3e64e12a3687/src/state/postgres-schema.generated/sqlite-agent-catalogs.json
"""
import collections
import datetime as dt
import json
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from logs import ZstdDecoderMissing, lines, pieces
from usage_sources import scope_of


class PartialOpenClawHistory(ValueError):
    """The store also contained unreadable events."""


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


# Only unwrap a timestamp for classification. Never rewrite accepted user text.
_CLOCK = re.compile(
    r"^(?:\[(?:[a-z]{3}\s+)?\d{4}-\d\d-\d\d[T ]\d\d:\d\d[^\]\n]{0,32}\]"
    r"|\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?\s+)\s*", re.I)


def automation_reason(record):
    """Inspect control fields only, including nested event metadata."""
    for meta in (record, record.get("metadata"), record.get("meta")):
        if not isinstance(meta, dict):
            continue
        for reason, keys in (
                ("heartbeat", ("isHeartbeat", "is_heartbeat")),
                ("scheduled", ("isCron", "is_cron", "cronJobId", "cron_job_id", "scheduleId", "schedule_id")),
                ("injected", ("isSynthetic", "is_synthetic", "isMeta", "isAutomated", "is_automated",
                              "isAutomation", "isCompactSummary", "isContextRestore", "isSystemPrompt"))):
            if any(meta.get(k) not in (None, False, "", "false", "0") for k in keys):
                return reason
        for field in ("source", "origin", "kind", "provenance", "promptSource", "turnOrigin",
                      "sessionKey", "session_key", "trigger"):
            value = meta.get(field)
            if not value:
                continue
            if isinstance(value, dict):
                value = ":".join(str(value.get(k, "")) for k in ("type", "kind", "source", "provider"))
            tokens = str(value).lower().replace("-", "_").split(":")
            if "heartbeat" in tokens:
                return "heartbeat"
            if any(t in ("cron", "scheduled", "scheduler", "cron_job") for t in tokens):
                return "scheduled"
            if any(t in ("context_restore", "context_recovery", "system_prompt", "automation",
                         "system", "subagent", "inter_session") for t in tokens):
                return "injected"


def notice_reason(text):
    probe = _CLOCK.sub("", text.strip(), count=1)
    if re.match(r"(?i)^(?:\[heartbeat\b|heartbeat_ok$|read heartbeat\.md(?:\s*"
                r"(?:\(if it exists\)|if it exists\b|\(workspace context\)|[.,]?\s*$)))", probe):
        return "heartbeat"
    if re.match(r"(?i)^(?:\[(?:cron[:\s]|scheduled\b)|you are running in a cron\b)", probe):
        return "scheduled"
    if re.match(r"(?i)^(?:\[(?:system message|subagent|context (?:restore|recovery)|role prompt)\b"
                r"|<(?P<tag>context[-_]restore|system[-_]prompt|role[-_]prompt)\b[^>]*>"
                r"[\s\S]*</(?P=tag)>\s*$|this session is being continued from a previous conversation"
                r" that ran out of context\.)", probe):
        return "injected"


def _typed(msg):
    text = msg.get("content", msg.get("text"))
    if isinstance(text, list):
        text = "\n".join(x["text"] for x in text if isinstance(x, dict)
                         and x.get("type") in ("text", "input_text") and isinstance(x.get("text"), str))
    return text if isinstance(text, str) else ""


def turn_scope(event):
    """Who opened a turn. A session of one's own can also hold heartbeat turns."""
    msg = event["message"] if isinstance(event.get("message"), dict) else event
    unattended = (automation_reason(event) or automation_reason(msg)
                  or msg.get("role") == "user" and notice_reason(_typed(msg)))
    return scope_of(event) or scope_of(msg) or ("auto" if unattended else None)


def _extract(event, created_at, sid, excluded=None):
    if event.get("type") != "message":
        return
    msg = event.get("message")
    if not isinstance(msg, dict) or msg.get("role") != "user":
        return
    reason = automation_reason(event) or automation_reason(msg)
    if reason:
        if excluded is not None:
            excluded[reason] += 1
        return
    if any(r.get(k) for r in (event, msg) for k in ("sender", "senderId", "sender_id", "groupId",
           "isGroup", "isSynthetic", "isMeta", "internal", "isAutomated", "isHeartbeat", "isCron")):
        return
    sources = [obj.get(k) for obj in (event, msg) for k in ("provenance", "origin", "source", "kind")]
    if re.search(r"inter.session|heartbeat|cron|system|subagent|automation|delegated|external|channel", str(sources), re.I):
        return
    text = _typed(msg)
    if not text.strip():
        return
    reason = notice_reason(text)
    if reason:
        if excluded is not None:
            excluded[reason] += 1
        return
    if re.search(
            r"(?im)^\s*(?:\[(?:system|telegram|whatsapp|discord|slack|"
            r"signal|feishu|imessage|matrix)|(?:sender|conversation info|forwarded "
            r"message context|inbound context)\s*\(untrusted metadata\))", text):
        return
    return {"ts": _when(event.get("timestamp") or msg.get("timestamp") or created_at),
            "runtime": "OpenClaw", "session": sid, "project": "", "text": text.strip()}


def _events(db, fields, problems):
    """Yield (session, time, event JSON). Newer versions compress some events in place."""
    kept = " FROM transcript_events WHERE " + (
        "(message_role IS NULL OR message_role IN ('user','assistant'))" if "message_role" in fields else "1")
    order = " ORDER BY session_id," + ("seq" if "seq" in fields else "created_at")
    packed = {"seq", "event_zstd", "event_utf8_bytes"} <= fields
    inside = kept + " AND event_json IS NULL AND event_zstd IS NOT NULL" + order
    with tempfile.TemporaryDirectory() as folder:
        # Consecutive frames decode in one pass. Starting a decoder for each event would take minutes.
        frames = Path(folder)/"events"
        with frames.open("wb") as out:
            for (blob,) in db.execute("SELECT event_zstd" + inside) if packed else ():
                out.write(blob)
        sizes = [n for (n,) in db.execute("SELECT event_utf8_bytes" + inside)] if packed else ()
        with closing(pieces(frames, sizes)) as values:
            for sid, created, raw, compressed in db.execute(
                    "SELECT session_id,created_at,event_json," + ("event_zstd IS NOT NULL" if packed else "0") + kept + order):
                if raw is None:
                    try:
                        raw = next(values, None) if compressed else None
                    except OSError as ex:
                        problems.add(type(ex))
                if raw is None:
                    problems.add(PartialOpenClawHistory)
                else:
                    yield sid, created, raw


def _archives(db, problems):
    """Yield closed transcripts in the same form."""
    for sid, created, blob in db.execute("SELECT session_id,created_at,archive_blob FROM session_transcript_archives"):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"archive"
            path.write_bytes(blob)
            try:
                with closing(lines(path, collections.Counter())) as found:
                    for _, line in found:
                        if line.strip():
                            yield sid, created, line
            except OSError as ex:
                problems.add(type(ex))


def read_db(path, excluded=None, meter=None):
    """Yield readable personal events and count every call. Report partial coverage after the valid rows."""
    p = Path(path)
    if p.is_symlink() or not p.is_file():
        raise ValueError("Expected a regular OpenClaw database")
    problems = set()  # Types only. An exception would keep its cursor and the read lock alive.
    with closing(sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")

        def columns(table):
            return {r[1] for r in db.execute(f"PRAGMA table_info({table})")}

        events = columns("transcript_events")
        table = "session_windows" if columns("session_windows") else "sessions"
        windows = columns(table)
        if not events or not windows:
            raise ValueError("Unknown OpenClaw database layout")
        if not {"session_id", "session_key"} <= windows or not {"session_id", "event_json", "created_at"} <= events:
            raise ValueError("Unsupported OpenClaw transcript format")
        db.execute("BEGIN")  # Every query below has to see the same rows.
        fields = [k for k in ("session_id", "session_key", "session_scope", "chat_type", "channel", "acp_owned",
                              "parent_session_key", "spawned_by", "hook_external_content_source", "plugin_owner_id")
                  if k in windows]
        personal, scopes = set(), {}
        for values in db.execute("SELECT " + ",".join(fields) + " FROM " + table):
            row = dict(zip(fields, values))
            if _personal(row):
                personal.add(row["session_id"])
            scopes[row["session_id"]] = scope_of(dict(session_key=row["session_key"], isSubagent=row.get("spawned_by")))

        def read(sid, created, raw, quoted):
            record = json.loads(raw)
            if not isinstance(record, dict) or not isinstance(record.get("message"), dict):
                return None
            event = _extract(record, created, sid, excluded) if quoted else None
            if meter:
                if not record.get("timestamp") and not record["message"].get("timestamp"):
                    record["timestamp"] = created
                meter.observe(record, sid, scopes.get(sid) or turn_scope(record))
            return event

        stores = [(_events(db, events, problems), personal)]
        if {"session_id", "created_at", "archive_blob"} <= columns("session_transcript_archives"):
            stores.append((_archives(db, problems), ()))  # These sessions were reset or deleted.
        for store, quoted in stores:
            for sid, created, raw in store:
                try:
                    event = read(sid, created, raw, sid in quoted)
                except (TypeError, ValueError, RecursionError, OverflowError, OSError) as ex:
                    problems.add(type(ex))
                    continue
                if event:
                    yield event
    if ZstdDecoderMissing in problems:
        raise ZstdDecoderMissing("Some events are compressed")
    if problems:
        raise PartialOpenClawHistory("Some events are unreadable")
