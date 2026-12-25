"""Offline equivalent API value and public model names. Prefer list prices, never charge a partial breakdown as a full call."""
from functools import lru_cache
import json
import re

from price_data import RATES
from usage_sources import get, number


def lookup(model):
    if not isinstance(model, str) or len(model) > 256:
        return None
    name = model.strip().lower().rsplit("/", 1)[-1]
    name = re.sub(r"^(claude-(?:opus|sonnet|haiku)-\d+)\.(\d+)", r"\1-\2", name)
    return RATES.get(name) or RATES.get(re.sub(r"-(?:20\d{6}|20\d\d-\d\d-\d\d)$", "", name))


SPELLING = {"gpt": "GPT", "glm": "GLM", "oss": "OSS", "vl": "VL", "4o": "4o", "deepseek": "DeepSeek", "minimax": "MiniMax",
            "mimo": "MiMo", "qwq": "QwQ", "for": "for"}
# The words of listed names are public. So are Cursor's own model, Codex Spark and the plan name that Kimi Code logs.
WORDS = {word for name in RATES for word in name.split("-")} | {"composer", "spark", "for", "coding"}
BRANDS = {re.match("[a-z]+", name)[0] for name in RATES} - {"o"} | {"composer"}
NUMBER = re.compile(r"(?:\d\d){1,4}|(?:[a-z]|qwen|hy)?\d{1,3}(?:\.\d{1,2})?[a-z]?")
# Effort, speed, context window, plan and release date. None of them makes it another model.
VARIANT = re.compile(r"(?:-(?:minimal|low|medium|high|xhigh|max|none|auto|fast|thinking|free|pay|latest|\d+k|1m|v\d:\d|20\d\d-\d\d-\d\d)"
                     r"|[-@](?:\d\d){2,4}|:\w+|\[\w+\]|-?\(\w+\))$")


def spell(name):
    """gpt-5.6-sol as GPT-5.6 Sol. Previews and snapshots of one model share a name, so their dates are left out."""
    words = []
    for word in re.sub(r"(\d)-(\d)(?=-|$)", r"\1.\2", name).split("-"):
        if word in ("latest", "preview", "customtools") or re.fullmatch(r"(?:\d\d){1,4}", word):
            continue
        size = re.search(r"\d", word) and not re.match("o|hy|qwen", word)
        words.append(SPELLING.get(word) or (word.upper() if size else word if re.match(r"o\d", word) else word.capitalize()))
    return re.sub(r"^(GPT|GLM) (?=\d)", r"\1-", " ".join(words))


TITLES = {spell(name) for name in RATES}


@lru_cache(maxsize=1024)
def title(model):
    """What a page may call this model. One unknown word leaves just the brand, and a private alias stays out."""
    if model in TITLES:
        return model
    if not isinstance(model, str) or len(model) > 256:
        return ""
    name = re.sub(r"\s+", "-", model.strip().lower().rsplit("/", 1)[-1])
    name = re.sub(r"^(?:[a-z]+\.)*anthropic\.", "", name)
    name = re.sub(r"^claude-(\d+(?:[.-]\d)?)-(opus|sonnet|haiku)", r"claude-\2-\1", name)
    name = re.sub(r"^(claude-[a-z]+-\d)[.-]0\b", r"\1", name)  # claude-sonnet-4-0 is claude-sonnet-4.
    name = re.sub(r"^k(?=\d)", "kimi-k", name)  # Kimi Code leaves its own brand out.
    name = re.sub(r"(?<=\d)p(?=\d)", ".", name)  # Some hosts write k2p5 for k2.5.
    brand = re.match(r"[a-z]*", name)[0]
    while spell(name) not in TITLES and VARIANT.search(name):
        name = VARIANT.sub("", name)
    if spell(name) not in TITLES and not (brand in BRANDS and all(w in WORDS or NUMBER.fullmatch(w) for w in name.split("-"))):
        name = brand if brand in BRANDS else ""
    return spell(name)


def reported(value):
    if type(value) in (float, int) and 0 < value < 9_000_000:
        return round(value * 1_000_000_000)
    return 0


def logged_cost(rt, row):
    try:
        if rt == "Cursor":
            cents = row["tokenUsage"].get("totalCents")
            if type(cents) in (int, float):
                return reported(cents / 100)
        if rt in ("OpenCode", "Kilo CLI", "MiMo Code"):
            return reported((row.get("info") or row).get("cost"))
        if rt in ("OpenClaw", "Pi", "Hermes"):
            return reported((row.get("message") or row)["usage"]["cost"]["total"])
    except (TypeError, AttributeError, KeyError, OverflowError):
        pass
    return 0


def quote(table, amount, inp, read, out, short=0, hour=0, reasoning=0):
    # Reasoning is included in out. Input thresholds include cached context.
    parts = (inp, read, out - reasoning, short, hour, reasoning)
    if not table or min(parts) < 0 or sum(parts) != amount:
        return 0
    context = amount - out
    rates = next(r for limit, r in reversed(table) if context > limit or limit == 0)
    if rates[-1] is None:
        rates = (*rates[:-1], rates[2])
    if any(n and rate is None for n, rate in zip(parts, rates)):
        return 0
    return number((sum(n * r for n, r in zip(parts, rates) if n) + 500) // 1000)


def estimate(rt, row, amount, model=None, breakdown=None):
    """Value and public model name. Unusable price metadata must never discard a valid usage count."""
    label = ""
    try:
        msg = row.get("message") or row
        if rt in ("OpenCode", "Kilo CLI", "MiMo Code"):
            msg = row.get("info") or row
        provider, info = row.get("providerData") or {}, row.get("modelInfo") or {}
        payload = msg.get("payload") or {}
        u = breakdown or msg.get("usage") or row.get("usage") or provider.get("usage") or provider.get("rawUsage") or {}
        name = (model or msg.get("model") or msg.get("modelID") or row.get("model") or row.get("model_name")
                or row.get("modelId") or row.get("model_id") or (row.get("extra_info") or {}).get("model")
                or provider.get("model") or provider.get("requestModelId") or info.get("modelId") or info.get("id")
                or payload.get("model") or u.get("model"))
        if rt in ("Cline", "Roo Code", "Kilo Code") and row.get("say") == "api_req_started":
            u = json.loads(row["text"])
            name = name or u.get("modelId") or u.get("model")
        label, table = title(name), lookup(name)
        if not table:
            return 0, label
        if rt == "Cursor":
            u = row["tokenUsage"]
            if "outputTokens" not in u:  # CSV exports put the entire total in inputTokens.
                return 0, label
            def cursor_count(key):
                n = u.get(key, 0)
                return number(int(n) if isinstance(n, str) and n.isdigit() else n)

            parts = tuple(cursor_count(k) for k in ("inputTokens", "cacheReadTokens", "outputTokens", "cacheWriteTokens"))
        elif rt in ("OpenCode", "Kilo CLI", "MiMo Code"):
            u = msg["tokens"]
            cache = u.get("cache") or {}
            reason = get(u, "reasoning")
            parts = (get(u, "input"), get(cache, "read"), get(u, "output") + reason, get(cache, "write"), 0, reason)
        elif rt in ("OpenClaw", "Pi", "DeepSeek Harness"):
            parts = (get(u, "input"), get(u, "cacheRead"), get(u, "output"), get(u, "cacheWrite"))
        elif rt == "Kimi Code":
            u = u or payload["token_usage"]
            parts = (get(u, "inputOther", "input_other"), get(u, "inputCacheRead", "input_cache_read"),
                     get(u, "output"), get(u, "inputCacheCreation", "input_cache_creation"))
        elif rt in ("Gemini CLI", "Qwen Code") or (rt == "Qoder" and row.get("usageMetadata")):
            u = row.get("tokens") or row["usageMetadata"]
            read = get(u, "cached", "cachedContentTokenCount", "cached_tokens")
            reason = get(u, "thoughts", "thoughts_tokens", "thoughtsTokenCount")
            out = get(u, "output", "candidatesTokenCount", "output_tokens") + reason
            inp = get(u, "input", "promptTokenCount", "input_tokens") + get(u, "tool", "tool_tokens", "toolUsePromptTokenCount")
            parts = (inp - read, read, out, 0, 0, reason)
        elif rt == "Junie":
            parts = (get(row, "inputTokens", "input"), get(row, "cacheInputTokens", "cacheReadInputTokens", "cacheRead"),
                     get(row, "outputTokens", "output"), get(row, "cacheCreationInputTokens", "cacheWrite"))
        elif rt == "Kiro":
            u = row.get("token_usage") or row
            reason = get(u, "reasoning_tokens")
            parts = (get(u, "input_token_count", "input_tokens"), get(u, "cache_read_input_token_count", "cache_read_input_tokens"),
                     get(u, "output_token_count", "output_tokens") + reason,
                     get(u, "cache_write_input_token_count", "cache_write_input_tokens"), 0, reason)
        elif rt == "Antigravity CLI":
            reason = get(row, "thinking_output_tokens")
            out = get(row, "output_tokens") or get(row, "response_output_tokens") + reason
            parts = (get(row, "input_tokens"), get(row, "cache_read_tokens"), out,
                     get(row, "cache_write_tokens", "cache_creation_tokens"), 0, reason)
        elif rt == "Trae":
            u = row["extra_info"]
            parts = tuple(get(u, k) for k in ("input_token", "cache_read_token", "output_token", "cache_write_token"))
        elif rt in ("Cline", "Roo Code", "Kilo Code", "GitHub Copilot"):
            u = row if rt == "GitHub Copilot" else row.get("metrics") or u
            read = get(u, "cacheReads", "cacheReadTokens", "cache_read_tokens")
            write = get(u, "cacheWrites", "cacheWriteTokens", "cache_write_tokens")
            reason = get(u, "reasoning_tokens")
            out = get(u, "tokensOut", "outputTokens", "output_tokens") + reason
            parts = (amount - out - read - write, read, out, write, 0, reason)
        elif rt in ("Codex", "Claude Code", "WorkBuddy", "CodeBuddy", "Qoder", "Amp", "Command Code"):
            inp = get(u, "input_tokens", "inputTokens", "prompt_tokens", "cachedMissTokens", "cacheMissTokens")
            out = get(u, "output_tokens", "outputTokens", "completion_tokens")
            read = get(u, "cached_input_tokens", "cache_read_input_tokens", "cacheReadInputTokens",
                       "cacheTokens", "prompt_cache_hit_tokens", "cached_tokens")
            details = u.get("input_tokens_details") or u.get("prompt_tokens_details") or {}
            read = read or get(details, "cached_tokens")
            if rt == "Codex" and inp and u.get("cached_input_tokens") is None and details.get("cached_tokens") is None:
                return 0, label
            writes = u.get("cache_creation") or {}
            hour = get(writes, "ephemeral_1h_input_tokens")
            short = get(writes, "ephemeral_5m_input_tokens")
            if "cache_creation_input_tokens" in u or not writes:
                short = get(u, "cache_creation_input_tokens", "cacheCreationInputTokens", "cachedWriteTokens") - hour
            if rt == "Codex" or (rt != "Claude Code" and inp + out == amount):
                inp -= read
            parts = (inp, read, out, short, hour, get(u, "reasoning_output_tokens"))
        else:
            return 0, label
        return quote(table, amount, *parts), label
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError):
        return 0, label
