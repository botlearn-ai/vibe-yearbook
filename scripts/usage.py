"""Local model-call counters. Only timestamps, opaque keys, counts and optional estimates leave the reader."""
import calendar
from collections import Counter, deque
from datetime import datetime, timezone
import hashlib
import json
import re

import pricing
from usage_sources import NATIVE, calls, get, number

SOURCES = ("Claude Code", "Codex", "Kimi Code", "Gemini CLI", "OpenClaw") + NATIVE
# Never include a user-defined client, provider, model or account label in the HTML.
GRAPH_NAMES = {re.sub("[^a-z0-9]", "", name.lower()): name for name in SOURCES + (
    "Hermes", "Goose", "Zed", "Droid", "Devin", "Grok", "Warp", "Kilo", "Cherry Studio",
    "Antigravity", "Augment", "Kimi", "Claude Desktop", "LM Studio", "Windsurf", "OpenHands",
    "OpenCode Review", "Codex Desktop", "Codex CLI", "Crush", "OpenAI", "OpenRouter",
    "Prime Agent", "Sakana Fugu", "Codebuff", "Freebuff", "Oh My Pi", "Senpi", "Kimchi",
    "Reasonix", "Kimi Work", "Mux", "Gajae Code", "Unsloth Studio", "Hindsight", "Jcode",
    "ZCode", "Devin Desktop", "Synthetic", "DeepSeek Harness", "MiniMax Code", "Fx", "Muse Code",
    "Aside", "Mistral Vibe", "Proma", "BB", "Capy", "Devin Cloud", "Factory Cloud", "Raven", "Empryo")}
GRAPH_NAMES.update(claude="Claude Code", kimi="Kimi Code", copilot="GitHub Copilot",
                   gemini="Gemini CLI", qwen="Qwen Code", qodercn="Qoder", kilo="Kilo CLI",
                   micode="MiMo Code", omp="Oh My Pi", prime="Prime Agent", dsh="DeepSeek Harness",
                   gjc="Gajae Code", mcode="MiniMax Code", vibe="Mistral Vibe", traecli="Trae", workbuddyai="WorkBuddy")


def combined(u):
    # Codex input includes cached context; output already includes reasoning.
    return get(u, "total_tokens") or get(u, "input_tokens") + get(u, "output_tokens")


def digest(parts):
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()[:32]


class Meter:
    """One per transcript. Never use file modification times to assign a year."""
    def __init__(self, runtime, stamp, year, zone, cutoff):
        self.runtime, self.stamp, self.year = runtime, stamp, year
        self.zone, self.cutoff = zone, cutoff
        self.calls, self.previous, self.muted = [], {}, set()
        self.skips = Counter()
        self.codex_pairs = deque(maxlen=64)
        self.responses = set()
        self.models = {}

    def observe(self, row, sid, blocked=False):
        if self.runtime not in SOURCES or not isinstance(row, dict):
            return
        try:
            if self.runtime in NATIVE:
                if not blocked:
                    for ts, key, n, *details in calls(self.runtime, row, str(sid)):
                        call = details[0] if details else row
                        self._store(str(sid), ts, key, n, cost=pricing.estimate(self.runtime, call, n),
                                    logged=pricing.logged_cost(self.runtime, row))
            else:
                self._read(row, str(sid), blocked)
        except (TypeError, AttributeError, KeyError, ValueError, OSError, OverflowError, RecursionError):
            self.skips["invalid"] += 1

    def _read(self, row, sid, blocked):
        rt = self.runtime
        msg = row.get("message") or row
        if not isinstance(msg, dict):
            return
        role = msg.get("role") or row.get("type")
        if rt == "OpenClaw" and role == "user":
            (self.muted.add if blocked else self.muted.discard)(sid)
        if blocked or sid in self.muted:
            return
        ts = row.get("timestamp") or msg.get("timestamp") or row.get("time")
        ident = row.get("id")
        response = row.get("type") == "token_usage_record"
        breakdown = {}
        model = None
        if rt == "Codex":
            payload = row.get("payload") or row
            if row.get("type") == "turn_context":
                self.models[sid] = payload.get("model")
                return
            model = payload.get("model") or self.models.get(sid)
        if rt == "Codex" and response:
            p = row["payload"]
            ident = p.get("response_id") or ident
            breakdown = p["usage"]
            amount = combined(breakdown)
        elif rt == "Codex":
            p = row.get("payload") or row
            if not isinstance(p, dict) or p.get("type") != "token_count" or not p.get("info"):
                return
            info = p["info"]
            total = combined(info.get("total_token_usage") or {})
            breakdown = info.get("last_token_usage") or {}
            last = combined(breakdown)
            prev = self.previous.get(sid)
            if total:
                if total == prev:
                    return
                self.previous[sid] = total
                ident = [sid, total]
            if last:
                amount = last
            elif total and prev is not None and total > prev:
                amount = total - prev
            else:
                # An initial cumulative snapshot may include prior years or a resumed thread.
                self.skips["no_baseline"] += 1
                return
        elif rt == "Claude Code" and role == "assistant" and msg.get("usage"):
            u = msg["usage"]
            amount = sum(get(u, k) for k in ("input_tokens", "output_tokens",
                                             "cache_read_input_tokens", "cache_creation_input_tokens"))
            if "cache_creation_input_tokens" not in u and u.get("cache_creation"):
                amount += sum(get(u["cache_creation"], k) for k in
                              ("ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens"))
            if msg.get("id"):
                ident = [msg["id"], row.get("requestId")]
        elif rt == "Kimi Code":
            if row.get("type") == "usage.record" and row.get("usageScope") == "turn":
                u = row["usage"]
                ident = row.get("requestId") or ident
            elif msg.get("type") == "StatusUpdate" and msg.get("payload"):
                u = msg["payload"].get("token_usage")
                ident = msg["payload"].get("message_id") or ident
                if not u:
                    return
            else:
                return
            amount = (get(u, "inputOther", "input_other") + get(u, "output") +
                      get(u, "inputCacheRead", "input_cache_read") +
                      get(u, "inputCacheCreation", "input_cache_creation"))
        elif rt == "Gemini CLI" and role in ("gemini", "assistant", "model") and row.get("tokens"):
            u = row["tokens"]
            amount = get(u, "total", "totalTokenCount", "total_tokens") or (
                get(u, "input", "promptTokenCount", "input_tokens") +
                get(u, "output", "candidatesTokenCount", "output_tokens") +
                get(u, "thoughts", "thoughts_tokens", "thoughtsTokenCount") +
                get(u, "tool", "tool_tokens", "toolUsePromptTokenCount"))
        elif rt == "OpenClaw" and role == "assistant" and msg.get("usage"):
            if (msg.get("api") == "openclaw-transcript" or msg.get("model") == "delivery-mirror"
                    or str(msg.get("idempotencyKey", "")).startswith("codex-app-server:")):
                self.skips["mirror"] += 1
                return
            u = msg["usage"]
            amount = get(u, "totalTokens", "total_tokens") or sum(
                get(u, k) for k in ("input", "output", "cacheRead", "cacheWrite"))
            ident = ident or msg.get("id")
        else:
            return
        cost = pricing.estimate(rt, row, amount, model, breakdown)
        self._store(sid, ts, ident, amount, response, breakdown, cost=cost, logged=pricing.logged_cost(rt, row))

    def workbuddy_summary(self, sid, updated, amount):
        try:
            self._store(str(sid), updated, [sid, updated], amount, summary=True)
        except (ValueError, OverflowError, TypeError, OSError):
            self.skips["invalid"] += 1

    def _store(self, sid, ts, ident, amount, response=False, u=None, summary=False, cost=0, logged=0):
        rt = self.runtime
        if not number(amount):
            return
        at = self.stamp(ts, self.zone)
        if at > self.cutoff:
            self.skips["future"] += 1
            return
        when = at.astimezone(timezone.utc).isoformat()
        key = digest([rt, ident or [sid, when, amount]])
        record = [rt, when, key, amount]
        if rt == "Codex":
            if response:
                if key in self.responses:
                    return
                self.responses.add(key)
            # Late confirmations can cross turn, day and year boundaries.
            # Require matching breakdowns when both records carry them.
            detail = tuple(u.get(k) for k in ("input_tokens", "output_tokens",
                                             "cached_input_tokens", "reasoning_output_tokens"))
            for prior in self.codex_pairs:
                other_sid, other_amount, other_type, other_detail, other_time, original = prior
                if sid != other_sid or amount != other_amount or response == other_type:
                    continue
                if any(a != b for a, b in zip(detail, other_detail) if None not in (a, b)):
                    continue
                detailed = all(x is not None for x in detail[:2] + other_detail[:2])
                if (response or not detailed) and abs((at - other_time).total_seconds()) > 5:
                    continue
                if cost and len(original) == 4:
                    original.append({"usdNano": cost})
                self.codex_pairs.remove(prior)
                return
            self.codex_pairs.append((sid, amount, response, detail, at, record))
        if at.year != self.year:
            return
        if rt == "WorkBuddy":
            record.append(("s" if summary else "d") + digest([rt, sid]))
        if cost:
            record.append({"usdNano": cost})
        elif logged:
            record.append({"loggedNano": logged})
        self.calls.append((sid, record))


def aggregate(rows, year, zone):
    # Copies and streaming updates can share a request key. Keep the largest snapshot.
    unique, details, fallback = {}, set(), {}
    for row in rows:
        cost = logged = 0
        if isinstance(row, list) and row and isinstance(row[-1], dict):
            if set(row[-1]) == {"usdNano"}:
                cost = number(row[-1]["usdNano"])
            elif set(row[-1]) == {"loggedNano"}:
                logged = number(row[-1]["loggedNano"])
            else:
                raise ValueError("Invalid price")
            row = row[:-1]
        if not isinstance(row, list) or len(row) not in (4, 5):
            raise ValueError("Invalid usage record")
        rt, when, key, amount = row[:4]
        if rt not in SOURCES or not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
            raise ValueError("Invalid usage source or key")
        if not isinstance(when, str) or not number(amount):
            raise ValueError("Invalid usage timestamp or count")
        at = datetime.fromisoformat(when)
        if at.tzinfo is None:
            raise ValueError("Missing usage timezone")
        at = at.astimezone(zone)
        if at.year == year:
            entry = (amount, at.date().isoformat(), cost, logged)
            if len(row) == 5:
                tag = row[4]
                if rt != "WorkBuddy" or not isinstance(tag, str) or not re.fullmatch("[ds][a-f0-9]{32}", tag):
                    raise ValueError("Invalid session reference")
                if tag.startswith("s"):
                    fallback[rt, key] = (tag[1:], entry)
                    continue
                details.add(tag[1:])
            unique[rt, key] = max(unique.get((rt, key), (0, "")), entry)
    used_summary = False
    for key, (session, entry) in fallback.items():
        if session not in details:
            unique[key] = entry
            used_summary = True
    result = summarize(unique)
    covered = sum(n for n, _, cost, logged in unique.values() if cost or logged)
    add_estimate(result, covered, sum(c + logged for _, _, c, logged in unique.values()))
    if result and any(entry[3] for entry in unique.values()):
        result["includesLoggedCost"] = True
    if result and used_summary:
        result["workbuddySummary"] = True
    return result


def add_estimate(result, covered, cost):
    if result and cost and 0 < covered <= result["total"]:
        result.update(pricedTokens=number(covered), usdNano=number(cost))


def summarize(unique):
    if not unique:
        return None
    monthly, agents, daily = [0] * 12, Counter(), Counter()
    for (rt, _), (amount, day, _, _) in unique.items():
        monthly[int(day[5:7])-1] += amount
        agents[rt] += amount
        daily[day] += amount
    peak = min(daily, key=lambda day: (-daily[day], day))
    return dict(total=number(sum(monthly)), monthly=monthly, agents=dict(agents),
                peakDay=peak, peak=daily[peak])


def graph(path, year):
    """Use exactly one Tokscale graph export. Dates are already bucketed in its source zone."""
    doc = json.loads(path.read_bytes())
    if not isinstance(doc, dict) or not isinstance(doc.get("contributions"), list):
        raise ValueError("需要 Tokscale graph JSON")
    counts = Counter()
    dates = set()
    covered = cost = 0
    for item in doc["contributions"]:
        day = item["date"]
        date = datetime.strptime(day, "%Y-%m-%d").date()
        if date.isoformat() != day or day in dates:
            raise ValueError("日期重复或无效")
        dates.add(day)
        if date.year != year:
            continue
        day_total = 0
        for row in item["clients"]:
            name = GRAPH_NAMES.get(re.sub("[^a-z0-9]", "", row["client"].lower()), "其他助手")
            u = row["tokens"]
            n = (get(u, "input") + get(u, "output") + get(u, "cacheRead", "cache_read")
                 + get(u, "cacheWrite", "cache_write") + get(u, "reasoning"))
            day_total += n
            if n:
                counts[name, day] += n
                price = pricing.reported(row.get("cost"))
                if price and row.get("costIsComplete", True) is True:
                    covered += n
                    cost += price
        if day_total != number(item["totals"]["tokens"]):
            raise ValueError("Tokscale 当日总量不符")
    result = summarize({(rt, day): (value, day, 0, 0) for (rt, day), value in counts.items()})
    if result:
        result["source"] = "tokscale"
        add_estimate(result, covered, cost)
    return result


def read_files(files):
    for file in files:
        with file.open("rb") as stream:
            for line in stream:
                if line.strip():
                    yield json.loads(line)


def public(data, year):
    """Project only bounded public fields. Never embed raw usage records or arbitrary labels."""
    total = number(data["total"])
    monthly = [number(n) for n in data["monthly"]]
    agents = {name: number(n) for name, n in data["agents"].items()}
    peak, day = number(data["peak"]), data["peakDay"]
    date = datetime.strptime(day, "%Y-%m-%d")
    if (not total or len(monthly) != 12 or sum(monthly) != total or sum(agents.values()) != total
            or not set(agents) <= (set(GRAPH_NAMES.values()) | {"其他助手"}) or date.year != year or date.date().isoformat() != day
            or not 0 < peak <= monthly[date.month-1]
            or any(n > peak * calendar.monthrange(year, i)[1] for i, n in enumerate(monthly, 1))):
        raise ValueError("Token 统计不符")
    result = dict(total=total, monthly=monthly, agents=agents, peak=peak, peakDay=day)
    add_estimate(result, number(data.get("pricedTokens", 0)), number(data.get("usdNano", 0)))
    if data.get("includesLoggedCost") is True:
        result["includesLoggedCost"] = True
    if data.get("workbuddySummary") is True:
        result["workbuddySummary"] = True
    if data.get("source") == "tokscale":
        result["source"] = "tokscale"
    return result
