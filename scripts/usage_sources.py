"""Local formats with explicit call/turn counters. No estimation or network access."""
import json
import re

NATIVE = ("WorkBuddy", "CodeBuddy", "Qoder", "OpenCode", "Pi", "Cursor", "Trae",
          "GitHub Copilot", "Cline", "Roo Code", "Kilo Code", "Kiro", "Antigravity CLI",
          "Qwen Code", "Amp", "Junie", "Command Code", "Kilo CLI", "MiMo Code", "Hermes", "DeepSeek Harness")
MAX = 2**53 - 1
DELEGATED = ("isSidechain", "isSubagent", "is_subagent", "parentAgentId", "parent_agent_id", "subagentId")
UNATTENDED = ("isAutomation", "isAutomated", "is_automated", "isCron", "is_cron", "isHeartbeat", "is_heartbeat",
              "automationId", "automation_id", "scheduleId", "schedule_id")
ORIGINS = ("source", "origin", "promptSource", "turnOrigin", "sessionKey", "session_key", "thread_source",
           "threadSource", "provenance", "kind")


def scope_of(row):
    """Who started a call: "sub" for delegated work, "auto" for unattended work, None for the rest."""
    origin = str([row[k] for k in ORIGINS if row.get(k)])
    if any(row.get(k) for k in DELEGATED) or re.search(r"sub[ _-]?agent|delegat|guardian", origin, re.I):
        return "sub"
    if any(row.get(k) for k in UNATTENDED) or re.search(
            r"cron|automati(?:on|c)|scheduled|heartbeat|\bexec\b", origin, re.I):
        return "auto"
    return None


def number(n):
    if type(n) is not int or not 0 <= n <= MAX:
        raise ValueError
    return n


def get(obj, *keys):
    if not isinstance(obj, dict):
        raise ValueError
    for k in keys:
        if k in obj and obj[k] is not None:
            return number(obj[k])
    return 0


def buckets(u, *fields):
    return sum(get(u, k) for k in fields)


def buddy(u):
    # Some providers include cache hits in prompt_tokens. Never add them to a gross total.
    total = get(u, "total_tokens", "totalTokens")
    if total:
        return total
    fresh = get(u, "cachedMissTokens", "cacheMissTokens", "input_tokens", "inputTokens")
    out = get(u, "output_tokens", "outputTokens", "completion_tokens")
    cached = (get(u, "cache_read_input_tokens", "cacheReadInputTokens", "cacheTokens",
                  "prompt_cache_hit_tokens", "cached_tokens")
              + get(u, "cache_creation_input_tokens", "cacheCreationInputTokens", "cachedWriteTokens",
                    "prompt_cache_write_tokens"))
    if not fresh and get(u, "prompt_tokens"):
        # The OpenAI spelling is gross. Thinking is part of completion_tokens as well.
        return max(get(u, "prompt_tokens"), cached) + out
    return fresh + out + cached + get(u, "completion_thinking_tokens", "completionThinkingTokens", "reasoningTokens")


def gross_prompt(ts, protocol):
    """Roo Code and Kilo Code count cached context inside tokensIn since 2 November 2025."""
    try:
        recent = int(ts) >= 1762041600000
    except ValueError:
        recent = str(ts) >= "2025-11-02"
    return recent or str(protocol).lower().split("/")[-1] == "openai"


def calls(rt, row, sid):
    """Yield (timestamp, stable identity or None, count[, per-call details]). Ignore summaries mixed into detailed logs.

    Short or numbered ids repeat between machines and sessions. Pair them with the time of the call."""
    msg = row.get("message")
    if not isinstance(msg, dict):
        msg = row
    role = msg.get("role") or row.get("role") or row.get("type")
    ts = row.get("timestamp") or msg.get("timestamp") or row.get("ts")
    key = row.get("id") or msg.get("id")
    u = msg.get("usage") or row.get("usage") or {}
    if rt in ("WorkBuddy", "CodeBuddy"):
        if row.get("status") not in (None, "completed"):
            return
        if role != "assistant" and row.get("type") != "function_call":
            return
        provider = row.get("providerData") or {}
        u = u or provider.get("usage") or provider.get("rawUsage")
        if u:
            key = provider.get("messageId") or provider.get("traceId") or key
            yield ts, [sid, key] if key else None, buddy(u)
    elif rt == "Qoder" and (role == "assistant" or row.get("type") == "model.response.completed"):
        u = u or row.get("usageMetadata") or row.get("token_usage") or row.get("data")
        if u and "context_usage_ratio" in u and "input_tokens" in u:
            # Managed Qoder prompts already include cache reads. Do not estimate scrubbed counts.
            amount = max(get(u, "input_tokens"), get(u, "cache_read_input_tokens")) + get(u, "output_tokens")
            yield ts, msg.get("id") or row.get("request_id") or key, amount
            return
        if u:
            amount = get(u, "totalTokenCount") or (
                buckets(u, "promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount")
                if "promptTokenCount" in u else buddy(u))
            yield ts, msg.get("id") or key, amount
    elif rt in ("OpenCode", "Kilo CLI", "MiMo Code"):
        meta = row.get("info") or row
        if meta.get("role") != "assistant" or not meta.get("tokens"):
            return
        if meta.get("providerID") == "claude-agent":
            return  # Runs Claude Code, which logs these calls itself.
        u, cache = meta["tokens"], meta["tokens"].get("cache") or {}
        parts = [get(u, k) for k in ("input", "output", "reasoning")] + [get(cache, k) for k in ("read", "write")]
        time = meta.get("time") or {}
        created = time.get("created") if isinstance(time, dict) else time
        # A fork repeats earlier messages under new ids. Their time and counters stay the same.
        yield created or ts, [created, meta.get("modelID"), parts] if created else meta.get("id") or key, sum(parts)
    elif rt == "Pi" and u and role in ("assistant", "toolResult", "compaction", "branch_summary", "usage"):
        # A branched session repeats earlier entries with the same id and time.
        yield ts, [key, ts] if key else None, (get(u, "totalTokens") or
                                               buckets(u, "input", "output", "cacheRead", "cacheWrite"))
    elif rt in ("Hermes", "DeepSeek Harness") and u:
        yield ts, key, buckets(u, "input", "output", "cacheRead", "cacheWrite")
    elif rt == "Qwen Code" and role == "assistant" and row.get("usageMetadata"):
        u = row["usageMetadata"]
        yield ts, key, get(u, "totalTokenCount") or buckets(u, "promptTokenCount", "candidatesTokenCount",
                                                               "thoughtsTokenCount", "toolUsePromptTokenCount")
    elif rt == "Command Code" and role == "assistant" and u:
        yield ts, [key, ts] if key else None, buckets(u, "inputTokens", "outputTokens")
    elif rt == "Amp" and role == "assistant" and u:
        ts = u.get("timestamp") or ts
        yield ts, [sid, key, ts] if key else None, buckets(u, "inputTokens", "outputTokens",
                                                           "cacheReadInputTokens", "cacheCreationInputTokens")
    elif rt == "Junie":
        event = (row.get("event") or {}).get("agentEvent") or {}
        if event.get("kind") == "LlmResponseMetadataEvent":
            for i, u in enumerate(event.get("modelUsage") or []):
                at = row.get("timestampMs")
                yield at, [sid, at, i], (get(u, "inputTokens", "input") + get(u, "outputTokens", "output")
                                         + get(u, "cacheInputTokens", "cacheReadInputTokens", "cacheRead")
                                         + get(u, "cacheCreationInputTokens", "cacheWrite")), u
    elif rt == "Cline" and role == "assistant" and row.get("metrics"):
        u = row["metrics"]
        yield ts, [sid, key, ts] if key else None, max(get(u, "inputTokens"), buckets(u, "cacheReadTokens", "cacheWriteTokens")) + get(u, "outputTokens")
    elif rt in ("Cline", "Roo Code", "Kilo Code") and row.get("say") == "api_req_started":
        u = json.loads(row["text"])
        cached = buckets(u, "cacheReads", "cacheWrites")
        gross = rt != "Cline" and gross_prompt(ts, u.get("apiProtocol"))
        prompt = get(u, "tokensIn")
        yield ts, [sid, key, ts] if key else None, (max(prompt, cached) if gross else prompt + cached) + get(u, "tokensOut")
    elif rt == "Cursor" and row.get("tokenUsage"):
        u = row["tokenUsage"]
        amount = 0
        for field in ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens"):
            n = u.get(field) or 0
            amount += number(int(n) if isinstance(n, str) and n.isdigit() else n)
        yield ts, row.get("usageEventId") or key or [row.get("conversationId"), ts, row.get("model"), amount], amount
    elif rt == "Trae" and row.get("session_id") and row.get("extra_info"):
        # The clock has whole seconds, so two calls can share it.
        at = row.get("usage_time")
        parts = [get(row["extra_info"], k) for k in ("input_token", "output_token", "cache_read_token", "cache_write_token")]
        yield at, [row["session_id"], at, key, parts], sum(parts)
    elif rt == "GitHub Copilot" and row.get("created_at"):
        prompt = max(get(row, "input_tokens"), buckets(row, "cache_read_tokens", "cache_write_tokens"))
        yield row["created_at"], [sid, row["created_at"], key], prompt + buckets(row, "output_tokens", "reasoning_tokens")
    elif rt == "Kiro":
        meta = (row.get("session_state") or {}).get("conversation_metadata") or {}
        for turn in meta.get("user_turn_metadatas") or []:
            at = turn.get("end_timestamp")
            yield at, [sid, turn.get("message_ids") or at], buckets(
                turn, "input_token_count", "output_token_count", "cache_read_input_token_count",
                "cache_write_input_token_count"), turn
        start = row.get("request_start_timestamp_ms") or row.get("stream_end_timestamp_ms")
        if start:
            yield start, [sid, key, start] if key else None, buckets(
                row.get("token_usage") or row, "input_tokens", "output_tokens",
                "cache_read_input_tokens", "cache_write_input_tokens", "reasoning_tokens")
    elif rt == "Antigravity CLI" and row.get("type") == "PLANNER_RESPONSE":
        out = get(row, "output_tokens") or buckets(row, "response_output_tokens", "thinking_output_tokens")
        yield row.get("created_at"), [sid, row["step_index"]] if "step_index" in row else key, (
            buckets(row, "input_tokens", "cache_read_tokens") + out
            + get(row, "cache_write_tokens", "cache_creation_tokens"))
