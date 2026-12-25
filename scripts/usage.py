"""Local model-call counters. Only timestamps, opaque keys, counts, public model names and optional estimates leave the reader."""
import calendar
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re

import pricing
from codex_usage import Rollout, split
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

OTHER = "其他模型"  # No model in the log, or a private name.


def digest(parts):
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()[:32]


# These keep one call in several places. Use only the first of detail, middle and summary per session.
STORES = ("WorkBuddy", "Antigravity CLI", "GitHub Copilot")


class Meter:
    """One per transcript. Never use file modification times to assign a year."""
    def __init__(self, runtime, stamp, year, zone, cutoff):
        self.runtime, self.stamp, self.year = runtime, stamp, year
        self.zone, self.cutoff = zone, cutoff
        self.store = "d"
        self.rollouts, self.turns = {}, {}
        self.skips = Counter()
        self._calls, self._anonymous = {}, Counter()

    @property
    def calls(self):
        """(session, exported row) for each distinct call."""
        # The last Codex response may still wait for its confirmation.
        for sid, rollout in self.rollouts.items():
            self._attempt(self._codex, sid, rollout, rollout.finish())
            self.skips["no_baseline"] += rollout.skipped
            rollout.skipped = 0
        result = []
        for key, (sid, when, (amount, cost, logged, model), scope, tag) in self._calls.items():
            extra = {k: v for k, v in (("usdNano", cost), ("loggedNano", logged), ("scope", scope), ("model", model)) if v}
            result.append((sid, [self.runtime, when, key, amount] + [v for v in (tag, extra) if v]))
        return result

    def copied(self, sid):
        """Whether the current Codex row repeats another thread's history."""
        rollout = self.rollouts.get(str(sid))
        return bool(rollout and rollout.copied)

    def observe(self, row, sid, scope=None):
        if self.runtime not in SOURCES or not isinstance(row, dict):
            return
        sid = str(sid)
        if self.runtime == "Codex":
            rollout = self.rollouts.get(sid) or self.rollouts.setdefault(sid, Rollout(sid))
            rollout.scope = scope
            self._attempt(self._codex, sid, rollout, rollout.read(row))
        else:
            self._attempt(self._native if self.runtime in NATIVE else self._read, row, sid, scope)

    def _attempt(self, read, *args):
        try:
            read(*args)
        except (TypeError, AttributeError, KeyError, ValueError, OSError, OverflowError, RecursionError):
            self.skips["invalid"] += 1

    def _codex(self, sid, rollout, found):
        for ts, ident, u, model in found:
            amount = split(u)[0]
            self._store(sid, ts, ident, amount, rollout.scope, pricing.estimate("Codex", {}, amount, model, u))

    def _native(self, row, sid, scope):
        for ts, key, n, *details in calls(self.runtime, row, sid):
            call = details[0] if details else row
            self._store(sid, ts, key, n, scope, pricing.estimate(self.runtime, call, n),
                        pricing.logged_cost(self.runtime, row))

    def _read(self, row, sid, scope):
        rt = self.runtime
        msg = row.get("message") or row
        if not isinstance(msg, dict):
            return
        role = msg.get("role") or row.get("type")
        if rt == "OpenClaw":
            # Replies belong to whatever opened the turn, e.g. a heartbeat.
            if role == "user":
                self.turns[sid] = scope
                return
            scope = scope or self.turns.get(sid)
        ts = row.get("timestamp") or msg.get("timestamp") or row.get("time")
        ident = row.get("id")
        if rt == "Claude Code" and role == "assistant" and msg.get("usage"):
            u = msg["usage"]
            if msg.get("id"):
                ident = [msg["id"], row.get("requestId")]
            amount = claude(u)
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
                    or str(msg.get("idempotencyKey", "")).startswith("codex-app-server:")
                    # These command line tools log the calls that OpenClaw makes through them.
                    or msg.get("api") == "cli" and re.search("claude|codex|gemini", str(msg.get("provider")))):
                self.skips["mirror"] += 1
                return
            u = msg["usage"]
            amount = get(u, "totalTokens", "total_tokens") or sum(
                get(u, k) for k in ("input", "output", "cacheRead", "cacheWrite"))
            # Event ids have eight digits. A forked session keeps the id and the time.
            ident = ident or msg.get("id")
            ident = ident and [ident, ts]
        else:
            return
        self._store(sid, ts, ident, amount, scope, pricing.estimate(rt, row, amount, None, u),
                    pricing.logged_cost(rt, row))
        if rt == "Claude Code":
            # An advisor model can answer inside the same response. The totals leave it out.
            for i, part in enumerate(u.get("iterations") or ()):
                if part.get("type") == "advisor_message":
                    n = claude(part)
                    self._store(sid, ts, ident and [ident, i], n, scope,
                                pricing.estimate(rt, {}, n, part.get("model"), part))

    def workbuddy_summary(self, sid, updated, amount):
        self.store = "s"
        self._attempt(self._store, str(sid), updated, [sid, updated], amount)

    def _store(self, sid, ts, ident, amount, scope=None, estimate=(0, ""), logged=0):
        rt = self.runtime
        if not number(amount):
            return
        at = self.stamp(ts, self.zone)
        if at > self.cutoff:
            self.skips["future"] += 1
            return
        when = at.astimezone(timezone.utc).isoformat()
        if not ident:
            # Equal calls can share a clock tick. Number them so copies of the file still match.
            ident = [sid, when, amount]
            n = self._anonymous[tuple(ident)]
            self._anonymous[tuple(ident)] += 1
            ident += [n] if n else []
        if at.year != self.year:
            return
        key = digest([rt, ident])
        cost, model = estimate
        counts = amount, cost, 0 if cost else logged, model
        if key in self._calls:
            _, first, known, other, _ = self._calls[key]
            when, counts, scope = combine((when, counts, scope), (first, known, other))
        self._calls[key] = sid, when, counts, scope, self.store + digest([rt, sid]) if rt in STORES else None


def claude(u):
    amount = sum(get(u, k) for k in ("input_tokens", "output_tokens",
                                     "cache_read_input_tokens", "cache_creation_input_tokens"))
    if "cache_creation_input_tokens" not in u and u.get("cache_creation"):
        amount += sum(get(u["cache_creation"], k) for k in
                      ("ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens"))
    return amount


def parse(row, zone):
    """Check one exported call. Rows may come from another device or an older version."""
    extra = {}
    if isinstance(row, list) and row and isinstance(row[-1], dict):
        *row, extra = row
    if (not set(extra) <= {"usdNano", "loggedNano", "scope", "daily", "model"} or {"usdNano", "loggedNano"} <= set(extra)
            or extra.get("scope", "sub") not in ("sub", "auto") or extra.get("daily", True) is not True):
        raise ValueError("Invalid usage details")
    if not isinstance(row, list) or len(row) not in (4, 5):
        raise ValueError("Invalid usage record")
    rt, when, key, amount, tag = (row + [""])[:5]
    if rt not in SOURCES or not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Invalid usage source or key")
    if len(row) == 5 and (rt not in STORES or not isinstance(tag, str) or not re.fullmatch("[dms][a-f0-9]{32}", tag)):
        raise ValueError("Invalid session reference")
    if not isinstance(when, str) or not number(amount):
        raise ValueError("Invalid usage timestamp or count")
    at = datetime.fromisoformat(when)
    if at.tzinfo is None:
        raise ValueError("Missing usage timezone")
    # A call has one model, the remainder of a day can have several.
    model = extra.get("model") or {}
    models = model if isinstance(model, dict) else {model: amount}
    models = tuple(sorted((pricing.title(name), number(n)) for name, n in models.items() if pricing.title(name)))
    counts = amount, number(extra.get("usdNano", 0)), number(extra.get("loggedNano", 0)), models
    return (rt, key), at.astimezone(zone), counts, tag, extra.get("scope"), "daily" in extra


def combine(a, b, largest=max):
    """Copies, forks and streaming updates share a key. Keep the largest snapshot at its first time."""
    scopes = a[2], b[2]
    *counts, model = largest(a[1], b[1])
    # Older exports and early snapshots can lack the model.
    return min(a[0], b[0]), (*counts, model or a[1][-1] or b[1][-1]), min(scopes) if all(scopes) else None


def merge(rows, year, zone):
    """One entry for each call in all exports: counts, day, store, scope and whether it is a daily remainder."""
    unique, best, unread = {}, {}, set()
    for row in rows:
        if isinstance(row, dict):
            if set(row) != {"unread"} or not re.fullmatch("[a-f0-9]{32}", str(row["unread"])):
                raise ValueError("Invalid coverage record")
            unread.add(row["unread"])
            continue
        key, at, counts, tag, scope, daily = parse(row, zone)
        if at.year != year:
            continue
        day = at.date().isoformat()
        if key in unique:
            old, first, _, other, _ = unique[key]
            # A daily remainder shrinks when another export still has more of the detail.
            day, counts, scope = combine((day, counts, scope), (first, old, other), min if daily else max)
        unique[key] = counts, day, tag, scope, daily
        if tag:
            session = key[0], tag[1:]
            best[session] = min(best.get(session, tag[0]), tag[0])
    return {key: v for key, v in unique.items() if not v[2] or best[key[0], v[2][1:]] == v[2][0]}, unread


def aggregate(rows, year, zone):
    unique, unread = merge(rows, year, zone)
    result = summarize({key: (counts[0], day) for key, (counts, day, *_) in unique.items()})
    if not result:
        return None
    parts, models = Counter(unreadLogs=len(unread)), Counter()
    covered = value = 0
    for (rt, _), ((n, cost, logged, named), _, tag, scope, daily) in unique.items():
        rest = n - sum(k for _, k in named)
        for name, k in (*named, (OTHER, rest)) if rest >= 0 else ((OTHER, n),):
            models[name] += k
        if cost or logged:
            covered += n
            value += cost + logged
        if logged:
            result["includesLoggedCost"] = True
        if rt == "WorkBuddy" and tag.startswith("s"):
            result["workbuddySummary"] = True
        if scope:
            parts["subagentTokens" if scope == "sub" else "automaticTokens"] += n
        if daily:
            parts["dailySummaryTokens"] += n
    add_estimate(result, covered, value)
    add_models(result, models)
    result.update({k: number(n) for k, n in parts.items() if n})
    return result


def add_models(result, models):
    if result and any(n for name, n in models.items() if name != OTHER):
        result["models"] = {name: number(n) for name, n in models.items() if n}


def add_estimate(result, covered, cost):
    if result and cost and 0 < covered <= result["total"]:
        result.update(pricedTokens=number(covered), usdNano=number(cost))


def summarize(unique):
    if not unique:
        return None
    monthly, agents, daily = [0] * 12, Counter(), Counter()
    for (rt, _), (amount, day) in unique.items():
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
    counts, models = Counter(), Counter()
    dates = set()
    covered = cost = 0
    latest = datetime.now(timezone.utc).date() + timedelta(days=1)
    for item in doc["contributions"]:
        day = item["date"]
        date = datetime.strptime(day, "%Y-%m-%d").date()
        if date.isoformat() != day or day in dates:
            raise ValueError("日期重复或无效")
        dates.add(day)
        if date.year != year or date > latest:
            continue
        day_total = 0
        priced = item["totals"].get("costIsComplete", True) is True
        for row in item["clients"]:
            name = GRAPH_NAMES.get(re.sub("[^a-z0-9]", "", row["client"].lower()), "其他助手")
            u = row["tokens"]
            n = (get(u, "input") + get(u, "output") + get(u, "cacheRead", "cache_read")
                 + get(u, "cacheWrite", "cache_write") + get(u, "reasoning"))
            day_total += n
            if n:
                counts[name, day] += n
                models[pricing.title(str(row.get("modelId"))) or OTHER] += n
                price = pricing.reported(row.get("cost"))
                if price and priced and row.get("costIsComplete", True) is True:
                    covered += n
                    cost += price
        if day_total != number(item["totals"]["tokens"]):
            raise ValueError("Tokscale 当日总量不符")
    result = summarize({(rt, day): (value, day) for (rt, day), value in counts.items()})
    if result:
        result["source"] = "tokscale"
        add_estimate(result, covered, cost)
        add_models(result, models)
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
    models = Counter()
    for name, n in (data.get("models") or {}).items():
        models[pricing.title(name) or OTHER] += number(n)
    if models and sum(models.values()) != total:
        raise ValueError("Token 统计不符")
    add_models(result, models)
    add_estimate(result, number(data.get("pricedTokens", 0)), number(data.get("usdNano", 0)))
    if data.get("includesLoggedCost") is True:
        result["includesLoggedCost"] = True
    if data.get("workbuddySummary") is True:
        result["workbuddySummary"] = True
    if data.get("source") == "tokscale":
        result["source"] = "tokscale"
    for key in ("subagentTokens", "automaticTokens", "dailySummaryTokens", "unreadLogs"):
        n = number(data.get(key, 0))
        if n > (total if key != "unreadLogs" else 10**7):
            raise ValueError("Token 统计不符")
        if n:
            result[key] = n
    return result
