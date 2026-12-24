"""Meter one Codex rollout. A response can be logged twice, and forks replay their parent's history."""
from collections import deque
import re

from usage_sources import get

UUID7 = re.compile(r"([0-9a-f]{8})-([0-9a-f]{4})-7[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def parent_of(meta):
    """The thread whose history opens this file. Spawned agents without one start empty."""
    source = meta.get("source")
    for key in ("subagent", "thread_spawn"):
        source = source.get(key) if isinstance(source, dict) else None
    return meta.get("forked_from_id") or (source or {}).get("parent_thread_id")


def born(ident):
    m = UUID7.fullmatch(ident) if isinstance(ident, str) else None
    return int(m[1] + m[2], 16) if m else None  # milliseconds


def split(u):
    """Total, input, output, cached and reasoning. The last two are already part of the others."""
    if not u:
        return None
    parts = (get(u, "input_tokens"), get(u, "output_tokens"),
             get(u, "cached_input_tokens", "cache_read_input_tokens"), get(u, "reasoning_output_tokens"))
    return (get(u, "total_tokens") or parts[0] + parts[1],) + parts


def same(a, b):
    # The two reports of a response can disagree about cache and reasoning.
    return a[1:3] == b[1:3] if any(a[1:3]) and any(b[1:3]) else a[0] == b[0]


class Rollout:
    def __init__(self, name=None):
        self.name = name  # Stands in for the thread id of a file without session_meta.
        self.sid = self.parent = self.model = self.turn = None
        self.replaying = self.user_fork = self.ancestor = False
        self.own_turns = set()
        self.total = self.inherited = self.last = None
        self.held = None  # A response still waiting for its token_count: usage, call, compacted
        self.settled, self.reported = deque(maxlen=16), deque(maxlen=16)
        self.skipped = 0

    @property
    def copied(self):
        """Rows here repeat the parent's history. A child's first turn can open before its turn_context."""
        return self.replaying and self.turn not in self.own_turns

    def read(self, row):
        """Yield (timestamp, identity or None, counters, model) once per response."""
        kind, p = row.get("type"), row.get("payload")
        if not isinstance(p, dict):
            return
        event = p.get("type") if kind == "event_msg" else None
        if kind == "session_meta":
            self._meta(p)
        elif self.replaying and not (kind == "turn_context" and self._is_own(p.get("turn_id"))):
            if event == "task_started":
                self._announce(p)
            elif event == "token_count" and p.get("info"):
                total = split(p["info"].get("total_token_usage"))
                self.total = self.inherited = total or self.total
        elif kind == "token_usage_record":
            if p.get("thread_id") in (None, self.sid) or self.sid is None:
                yield from self._settle()
                usage = split(p.get("usage"))
                if usage and usage[0]:
                    seen = self._take(self.reported, usage)
                    if seen:
                        # Already counted. The record can still add the model or the share of cached input.
                        yield seen[1:] + (p["usage"], p.get("model") or self.model)
                        return
                    ident = p.get("response_id")
                    call = (row.get("timestamp"), ident and ["response", ident], p["usage"], p.get("model"))
                    self.held = [usage, call, p.get("turn_id") or self.turn, False]
        elif kind == "compacted":
            if self.held:
                self.held[3] = True
        elif kind == "turn_context":
            self.replaying = False
            if self.held and self.held[2] != p.get("turn_id"):
                yield from self._settle()
            if self.turn != p.get("turn_id"):
                self._next_turn(p.get("turn_id"))
            self.model = p.get("model") or self.model
        elif event == "task_started":
            yield from self._settle()
            self._next_turn(p.get("turn_id"))
        elif event in ("task_complete", "turn_aborted"):
            if self.held and p.get("turn_id") in (None, self.held[2]):
                yield from self._settle()
        elif event == "token_count" and p.get("info"):
            yield from self._count(row.get("timestamp"), p["info"])

    def finish(self):
        yield from self._settle()

    def _meta(self, p):
        if self.sid is None:
            self.sid, self.parent = p.get("id"), parent_of(p)
            self.replaying = bool(self.parent)
            self.user_fork = p.get("thread_source") == "user"
        elif self.replaying and p.get("id") != self.sid:
            self.ancestor = True

    def _announce(self, p):
        self.turn = turn = p.get("turn_id")
        child = born(self.sid)
        at = born(turn)
        if at is None and child is not None:
            started = p.get("started_at")
            at = child if isinstance(started, (int, float)) and started >= child // 1000 else -1
        if turn and (child is None or at >= child):
            self.own_turns.add(turn)

    def _is_own(self, turn):
        """Inherited turns predate the child. Replayed rows all carry the time of the fork."""
        child, at = born(self.sid), born(turn)
        if child is None or not turn:
            return True
        if at is None or at == child:
            return not self.ancestor or self.user_fork or turn in self.own_turns
        return at > child

    def _next_turn(self, turn):
        self.turn, self.last = turn, None
        self.reported.clear()

    @staticmethod
    def _take(queue, usage):
        for prior in queue:
            if same(prior[0], usage):
                queue.remove(prior)
                return prior

    def _settle(self):
        """Count a response on its own. Its token_count may still follow, or never come."""
        if self.held:
            usage, call = self.held[:2]
            self.held = None
            self.settled.append((usage,))
            yield call[:3] + (call[3] or self.model,)

    def _count(self, when, info):
        total, last = split(info.get("total_token_usage")), split(info.get("last_token_usage"))
        if self.inherited:
            if total and (total[0] <= self.inherited[0] or
                          all(a <= b for a, b in zip(total[1:], self.inherited[1:]))):
                self.held = None
                return
            self.inherited = None
        usage, counters = self._advance(total, last, info)
        if not usage:
            if self.held and self.held[3]:
                yield from self._settle()
            return
        # The parent's id also merges copies of inherited rows that carry no usable turn id.
        ident = ["total", self.parent or self.sid or self.name, total] if total else [
            "last", self.sid or self.name, when, usage]
        model = info.get("model")
        if self.held and same(self.held[0], usage):
            detail, served = self.held[1][2:]
            model = model or served
            if counters.get("cached_input_tokens") is None:
                counters = detail
            self.held = None
        elif self._take(self.settled, usage):
            return
        else:
            if self.held and self.held[3]:
                yield from self._settle()
            self.held = None
            self.reported.append((usage, when, ident))
        yield when, ident, counters, model or self.model

    def _advance(self, total, last, info):
        """The increment behind this snapshot, or None for a repeated, stale or first cumulative one."""
        prev = self.total
        if not total:
            if not last or not last[0] or last == self.last:
                return None, None
            self.last = last
            if prev:
                self.total = tuple(a + b for a, b in zip(prev, last))
            return last, info["last_token_usage"]
        self.last = None
        if prev and total[0] == prev[0]:
            return None, None
        if prev and total[0] < prev[0]:
            # Slightly older snapshots can arrive late. A real reset drops much further.
            near = total[0] * 100 >= prev[0] * 98
            if total[0] and (near or last and last[0] and total[0] + 2 * last[0] >= prev[0]):
                return None, None
            self.total = total
            return (last, info["last_token_usage"]) if last and last[0] else (None, None)
        self.total = total
        if last and last[0]:
            return last, info["last_token_usage"]
        if prev is None:
            # It may include earlier years or another file.
            self.skipped += bool(total[0])
            return None, None
        delta = tuple(max(0, a - b) for a, b in zip(total, prev))
        return delta, dict(zip(("total_tokens", "input_tokens", "output_tokens",
                                "cached_input_tokens", "reasoning_output_tokens"), delta))
