"""Usage in stores that need more than one row at a time. No conversation text leaves these readers."""
import collections
import json
import re

from logs import lines
from usage_sources import get, scope_of

BAD = (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError, RecursionError)


def columns(db, table):
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def events(path, errors, wanted):
    """Parse only lines that mention a wanted event."""
    for _, line in lines(path, errors):
        if wanted.search(line):
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                errors["invalid_json_line"] += line.endswith(b"\n")
                continue
            if isinstance(row, dict):
                yield row


def hermes(db, meter):
    """Session totals, split by model where the store has them. Only the start of a session has a date."""
    fields = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
    if not {"id", "started_at", "source", "model", *fields} <= columns(db, "sessions"):
        raise ValueError("Unsupported Hermes store")
    seen = set()
    for table, session in (("session_model_usage", "session_id"), ("sessions", "id")):
        found = columns(db, table)
        if not {session, "model", *fields} <= found:
            continue
        usd = ("COALESCE(NULLIF(u.actual_cost_usd,0),u.estimated_cost_usd,0)"
               if {"actual_cost_usd", "estimated_cost_usd"} <= found else "0")
        totals = ",".join([f"SUM(COALESCE(u.{k},0))" for k in fields] + [f"SUM({usd})"])
        split = set()
        for sid, started, source, model, inp, out, read, write, cost in db.execute(
                f"SELECT s.id,s.started_at,s.source,u.model,{totals} FROM {table} u "
                f"JOIN sessions s ON s.id=u.{session} GROUP BY s.id,u.model"):
            if sid not in seen and inp + out + read + write:
                split.add(sid)
                meter.observe(dict(id=[sid, model], timestamp=started, model=model, usage=dict(
                    input=inp, output=out, cacheRead=read, cacheWrite=write, cost=dict(total=cost))),
                    sid, scope_of({"source": source}))
        seen |= split


DSH = re.compile(rb'"type":\s*"(?:session|request/header|llm/retry-started|assistant/(?:message|attempt)|compaction/summary)"')


def dsh_usage(kind, data):
    """Failed attempts and older messages only keep the samples of their stream. The last one is final."""
    if data.get("usage") and kind != "assistant/attempt":
        return data["usage"]
    if kind == "compaction/summary":
        return None
    chunks = [part.get("chunk") or {} for part in data.get("stream") or ()]
    return next((c.get("usage") for c in reversed(chunks) if c.get("type") == "usage"), None)


def dsh(path, errors, meter):
    """DeepSeek Harness. A later sample of a step replaces the earlier one unless the call was retried."""
    sid, model, scope, seed = path.parent.name, None, None, 0
    calls, last = [], None
    for row in events(path, errors, DSH):
        kind, data = row.get("type"), row.get("data") or {}
        try:
            step = data.get("turn"), data.get("step")
            if kind == "session":
                sid, seed = row.get("id") or sid, row.get("seedLength") or 0
                scope = "sub" if row.get("delegationDepth") else scope_of(row)
            elif kind == "request/header":
                model = data["header"]["config"].get("model") or model
            elif kind == "llm/retry-started":
                last = None if last and last[0] == step else last
            elif (row.get("seq") or 0) >= seed:  # Earlier events were copied from the parent session.
                u = dsh_usage(kind, data)
                if not u:
                    continue
                message = data.get("message") or {}
                source = message.get("source") or {}
                served = ((source.get("replayState") or {}).get("response") or {}).get("responseModel")
                ident = message.get("id") or data.get("compactionId") or data.get("attemptId")
                call = dict(id=[kind, ident] if ident else [sid, kind, row.get("seq")], timestamp=row.get("time"),
                            model=served or source.get("model") or model,
                            usage=dict(input=u.get("inputTokens"), output=u.get("outputTokens"),
                                       cacheRead=u.get("cacheReadTokens"), cacheWrite=u.get("cacheWriteTokens")))
                if last and last[0] == step and kind != "compaction/summary":
                    calls[last[1]] = call
                else:
                    last = (step, len(calls)) if None not in step and kind != "compaction/summary" else None
                    calls.append(call)
        except BAD:
            meter.skips["invalid"] += 1
    for call in calls:
        meter.observe(call, sid, scope)


def proto(buf):
    """First value of every field in a protobuf message. These files come without a schema."""
    at, found = 0, {}

    def varint():
        nonlocal at
        value = shift = 0
        while True:
            byte = buf[at]
            at += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
            shift += 7

    while at < len(buf):
        tag = varint()
        value = None
        if tag & 7 == 0:
            value = varint()
        elif tag & 7 == 2:
            size = varint()
            value = buf[at:at + size]
            at += size
        elif tag & 7 in (1, 5):
            at += 8 if tag & 7 == 1 else 4
        else:
            raise ValueError("Unsupported protobuf field")
        if at > len(buf):
            raise ValueError("Truncated protobuf message")
        found.setdefault(tag >> 3, value)
    return found


def dig(buf, *fields):
    for field in fields:
        buf = proto(buf).get(field) if isinstance(buf, bytes) else None
    return buf


def label(value):
    return value.decode(errors="replace").strip() if isinstance(value, bytes) else None


def clock(buf):
    parts = proto(buf) if isinstance(buf, bytes) else {}
    return parts[1] + (parts.get(2) or 0) / 10**9 if parts.get(1) else None


def antigravity(db, sid, meter):
    """One generation per row. Newer versions keep its time with the matching step."""
    if not {"idx", "data"} <= columns(db, "gen_metadata"):
        raise ValueError("Unsupported Antigravity store")
    times, started = {}, None

    def attempt(read, *args):
        try:
            return read(*args)
        except BAD:
            meter.skips["invalid"] += 1

    def step(blob):
        for key in (label(dig(blob, 9, 11)), dig(blob, 20, 3)):
            times[key] = clock(dig(blob, 1))

    def generation(idx, blob):
        chat = dig(blob, 1)
        u = proto(dig(chat, 4) or b"")
        inp, total, write, read, thinking, text = (u.get(k) or 0 for k in (2, 3, 4, 5, 9, 10))
        ident = label(u.get(11))
        if inp + total + write + read + thinking + text:
            meter.observe(dict(
                type="PLANNER_RESPONSE", id=ident or [sid, idx], model=label(dig(chat, 19)),
                created_at=clock(dig(chat, 9, 4)) or times.get(ident) or times.get(idx) or started,
                input_tokens=inp, cache_read_tokens=read, cache_write_tokens=write,
                output_tokens=max(total, text + thinking), thinking_output_tokens=thinking), sid)

    if "data" in columns(db, "trajectory_metadata_blob"):
        for (blob,) in db.execute("SELECT data FROM trajectory_metadata_blob LIMIT 1"):
            started = attempt(lambda: clock(dig(blob, 2)))
    if {"step_type", "metadata"} <= columns(db, "steps"):
        for (blob,) in db.execute("SELECT metadata FROM steps WHERE step_type=15 AND metadata IS NOT NULL"):
            attempt(step, blob)
    for idx, blob in db.execute("SELECT idx,data FROM gen_metadata ORDER BY idx"):
        attempt(generation, idx, blob)


def itemized(details, output):
    """Copilot lists what it charged. Without a line for reasoning, the output already includes it."""
    if not isinstance(details, list) or not all(isinstance(d, dict) for d in details):
        return False
    parts = {d.get("tokenType"): d.get("tokenCount") for d in details}
    return parts.get("output") == output and set(parts) <= {"input", "cache_read", "cache_write", "output"}


COPILOT = re.compile(rb'"session\.(?:start|model_change|usage_record|shutdown)"|"gen_ai\.usage\.')
CHARGED = ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens", "reasoningTokens")


class Copilot:
    """Session events or an OpenTelemetry export. The session database, if any, has the same calls."""
    def __init__(self, path, meter):
        self.sid = path.parent.name if path.name == "events.jsonl" else path.stem
        self.meter = meter
        self.model = self.whole = None
        self.detailed = False
        self.peaks = collections.defaultdict(lambda: [0] * 5)

    def charge(self, store, when, ident, model, counts, details=None):
        inp, out, read, write, reasoning = counts
        self.meter.store = store
        self.meter.observe(dict(created_at=when, id=ident, model=model, input_tokens=inp, output_tokens=out,
                                cache_read_tokens=read, cache_write_tokens=write,
                                reasoning_tokens=0 if itemized(details, out) else reasoning), self.sid)

    def read(self, row):
        kind, data = row.get("type"), row.get("data") or {}
        if self.whole is None:
            self.whole = kind == "session.start"
        if kind == "session.start":
            self.sid = data.get("sessionId") or self.sid
        elif kind == "session.model_change":
            self.model = data.get("newModel") or self.model
        elif kind == "session.usage_record":
            u = data["usage"]
            self.detailed = True
            self.charge("m", row.get("timestamp"), row.get("id"), u.get("model") or self.model,
                        [get(u, k) for k in CHARGED], (u.get("copilotUsage") or {}).get("tokenDetails"))
        elif kind == "session.shutdown":
            self.shutdown(row, data.get("modelMetrics") or {})
        elif isinstance(row.get("attributes"), dict):
            self.span(row, row["attributes"])

    def shutdown(self, row, metrics):
        """Older versions only log running totals per model when the session closes."""
        for name, entry in metrics.items():
            now, peak = [get(entry.get("usage") or {}, k) for k in CHARGED], self.peaks[name]
            self.peaks[name] = [max(pair) for pair in zip(now, peak)]
            if self.detailed:
                continue
            if self.whole or any(peak):
                self.charge("m", row.get("timestamp"), [row.get("id"), name], name,
                            [max(0, a - b) for a, b in zip(now, peak)])
            else:
                self.meter.skips["no_baseline"] += 1

    def span(self, row, attributes):
        if attributes.get("gen_ai.operation.name") != "chat" and not str(row.get("name")).startswith("chat "):
            return  # Agent spans repeat the sum of their chat spans.

        def count(*names):
            return next((int(attributes["gen_ai.usage." + n]) for n in names if attributes.get("gen_ai.usage." + n)), 0)

        read = count("cache_read.input_tokens", "cache_read_input_tokens")
        write = count("cache_write.input_tokens", "cache_creation.input_tokens", "cache_write_input_tokens",
                      "cache_creation_input_tokens")
        when = row.get("startTime") or row.get("endTime") or row.get("timestamp")
        if isinstance(when, list):
            when = when[0] + when[1] / 10**9
        self.sid = attributes.get("gen_ai.conversation.id") or row.get("traceId") or self.sid
        self.charge("s", when, attributes.get("gen_ai.response.id") or row.get("spanId"),
                    attributes.get("gen_ai.response.model") or attributes.get("gen_ai.request.model"),
                    [max(count("input_tokens"), read) + write, count("output_tokens"), read, write, 0])


def copilot(path, errors, meter):
    reader = Copilot(path, meter)
    for row in events(path, errors, COPILOT):
        try:
            reader.read(row)
        except BAD:
            meter.skips["invalid"] += 1
