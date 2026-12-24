"""Say what a Token total covers. Holds assistant names, dates and sums, but no paths or messages."""
import collections
import datetime as dt
import json
import os
from pathlib import Path
import re

from usage import GRAPH_NAMES, merge


def describe(rows, events, year, zone, cutoff, compare=True):
    """Totals, dates and empty months of each assistant, next to the local Tokscale count if there is one."""
    calls, unread = merge(rows, year, zone)
    agents, used, active = {}, collections.defaultdict(set), collections.defaultdict(set)
    for event in events:
        active[event["runtime"]].add(int(event["ts"][5:7]))
    for (name, _), ((n, *_), day, _, scope, daily) in calls.items():
        used[name].add(int(day[5:7]))
        item = agents.setdefault(name, dict(tokens=0, calls=0, first=day, last=day))
        item.update(first=min(item["first"], day), last=max(item["last"], day))
        item["tokens"] += n
        item["calls"] += not daily
        for key, counts in (("dailySummaryTokens", daily), ("subagentTokens", scope == "sub"), ("automaticTokens", scope == "auto")):
            if counts:
                item[key] = item.get(key, 0) + n
    for name in used.keys() | active.keys():
        months = used[name] | active[name]
        empty = [m for m in range(min(months), max(months) + 1) if m not in used[name]]
        if empty:
            # Deleted logs, or an assistant that does not write its usage down. Or simply nothing done.
            agents.setdefault(name, dict(tokens=0, calls=0))["monthsWithoutUsage"] = empty
    result = dict(agents=agents, unreadFiles=len(unread))
    try:
        other = tokscale(calls, year, cutoff) if compare and zone is None else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        other = None  # Only a cross-check. Its cache can change at any time.
    return dict(result, tokscale=other) if other else result


def tokscale(calls, year, cutoff):
    """Compare whole days with the cache of a local Tokscale install. It only knows retained logs."""
    root = Path(os.getenv("TOKSCALE_CONFIG_DIR") or Path.home()/".config/tokscale")
    days = json.loads((root/"cache/tui-data-cache.json").read_bytes())["data"]["daily"]
    # The last day was still running when it was saved.
    last = min(dt.date.fromisoformat(max(day["date"] for day in days)), cutoff.astimezone().date())
    through = (last - dt.timedelta(days=1)).isoformat()
    sums = collections.defaultdict(lambda: [0, 0])
    for (name, _), ((n, *_), day, _, _, daily) in calls.items():
        if day <= through and not daily:
            sums[name][0] += n
    for day in days:
        if day["date"] <= through and day["date"][:4] == f"{year:04d}":
            for client, item in day["sourceBreakdown"]:
                tokens = item["tokens"]
                name = GRAPH_NAMES.get(re.sub("[^a-z0-9]", "", client.lower()), "其他助手")
                sums[name][1] += sum(tokens.values()) if isinstance(tokens, dict) else tokens
    return dict(through=through, agents={name: dict(here=a, tokscale=b) for name, (a, b) in sorted(sums.items()) if a or b})
