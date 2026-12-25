"""Claude Code deletes old transcripts but keeps its own daily totals. Recover what the files no longer show."""
import collections
import datetime as dt
import json

from pricing import title
from usage import digest
from usage_sources import get, number

VERSION = 6  # These totals equal the deduplicated transcripts of the same day, cache included.
COUNTERS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")


def recover(root, calls, year, zone, cutoff, device):
    """Rows for the missing part of each day, and what they rest on. `calls` are all calls below the same root."""
    doc = json.loads((root/"stats-cache.json").read_bytes())
    saved = {row["date"]: sum(map(number, row["tokensByModel"].values())) for row in doc["dailyModelTokens"]}
    unique, seen, models = {}, collections.Counter(), collections.defaultdict(collections.Counter)
    for row in doc["dailyModelTokens"]:
        for name, n in row["tokensByModel"].items():
            models[row["date"]][title(name)] += n
    for _, when, key, amount, *extra in calls:
        # The client files a call under the local day.
        day = dt.datetime.fromisoformat(when).astimezone().date().isoformat()
        model = extra[-1].get("model", "") if extra and isinstance(extra[-1], dict) else ""
        unique[key] = max(unique.get(key, (0, "", "")), (amount, day, model))
    for amount, day, model in unique.values():
        seen[day] += amount
        models[day][model] -= amount
    today = cutoff.astimezone().date().isoformat()

    # Recent days still have every transcript, so they show whether both sides count the same way.
    recent = sorted(day for day in saved if day < today and saved[day] and seen[day])[-10:]
    equal = sum(abs(saved[day] - seen[day]) * 100 <= saved[day] for day in recent)
    trusted = equal * 2 >= len(recent) and (equal >= 3 or doc.get("dailyModelTokensVersion") == VERSION)
    # With another time zone, some calls of the first and last day belong to other years.
    edges = () if zone is None else (f"{year:04d}-01-01", f"{year:04d}-12-31")
    since = doc.get("firstSessionDate")
    missing = {day: n - seen[day] for day, n in sorted(saved.items())
               if n > seen[day] and day < today and day[:4] == f"{year:04d}" and day not in edges}
    rows = []
    for day, n in missing.items() if trusted else ():
        left = {name: k for name, k in models[day].items() if name and k > 0}
        rows.append(["Claude Code", dt.datetime.fromisoformat(day + "T12:00:00").astimezone(dt.timezone.utc).isoformat(),
                     digest(["Claude Code", "daily", since or device, day]), n,
                     dict({"daily": True}, **({"model": left} if left else {}))])
    facts = dict(since=str(since)[:10], equal_days=f"{equal}/{len(recent)}", added_days=len(rows),
                 added_tokens=sum(missing.values()) if trusted else 0)
    if not trusted:
        facts["unverified_tokens"] = sum(missing.values())
    # Older versions only kept a running total. It has no dates, so it cannot join a year or a month.
    total = sum(get(u, k) for u in (doc.get("modelUsage") or {}).values() for k in COUNTERS)
    undated = total - sum(saved.values()) - sum(
        n for day, n in seen.items() if day not in saved and day <= str(doc.get("lastComputedDate")))
    if undated > 0:
        facts.update(undated_tokens=undated, undated_before=min(saved, default=None))
    return rows, facts
