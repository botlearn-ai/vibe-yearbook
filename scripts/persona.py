#!/usr/bin/env python3
"""AI-use persona and record cards from human-only events. Numbers and refs only, no raw text.

The rules live in references/persona.md. Every axis reports the inputs that decided it,
so the writer can say why, and every label is phrased as a strength.
"""
from collections import Counter, defaultdict
from datetime import timedelta
import re
from statistics import median

CJK = re.compile(r"[㐀-鿿豈-﫿]")
WORD = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")
# A whole message that only lets the assistant keep going.
GO = re.compile(r"^(?:继续|继续吧|接着来|接着做|可以|可以的|好|好的|行|没问题|就这样|按你的来|照你说的做|"
                r"开始吧?|执行吧?|做吧|嗯|对|是的|ok|okay|go|go on|go ahead|continue|proceed|yes|yep|lgtm)"
                r"[\s。.!！~～]*$", re.I)
FLAGS = {
    "link": re.compile(r"https?://", re.I),
    "ask": re.compile(r"[?？]|吗|怎么|为什么|为啥|是不是|能不能|可不可以"),
    "picture": re.compile(r"截图|截屏|图片|这张图|screenshot|\.png|\.jpe?g", re.I),
    "rule": re.compile(r"以后|每次|永远|不要再|别再|记住|规范|原则|必须"),
}

# What the message asks for. Only used to tell one assistant's work from another's.
WORK = {
    "pr": ("提交和合并代码", re.compile(r"(?<![a-z])pr(?![a-z])|pull request|合并|合进|\bmerge\b", re.I)),
    "preview": ("看预览", re.compile(r"预览|preview", re.I)),
    "doc": ("读写文档", re.compile(r"文档|飞书|wiki|\bdocs?\b", re.I)),
    "design": ("做图和设计", re.compile(r"配图|做图|头图|海报|插画|设计稿|版式|figma", re.I)),
    "media": ("配音和视频", re.compile(r"配音|音频|视频|字幕|剪辑")),
    "ship": ("上线和同步", re.compile(r"上线|部署|发布|同步到|\b(?:deploy|prod)\b", re.I)),
    "data": ("查数据和分析", re.compile(r"数据|统计|表格|分析一下|对比一下")),
    "fix": ("修问题", re.compile(r"报错|修复|修一下|\b(?:bug|fix|error)\b", re.I)),
}
STANDOUT_MIN, STANDOUT_RATIO = 10, 1.5   # Enough messages, and clearly more than with any other assistant.


def flags(text):
    found = [k for k, rx in FLAGS.items() if rx.search(text)]
    found += ["work:" + k for k, (_, rx) in WORK.items() if rx.search(text)]
    if len(WORD.findall(text)) > 2 * len(CJK.findall(text)) and WORD.search(text):
        found.append("english")
    return tuple(found)


THANKS = re.compile(r"谢谢|多谢|感谢|辛苦|thanks?\b|thank you|\bthx\b", re.I)


def last_clause(text):
    """A short closing clause inside a longer message, not an entire repeated prompt."""
    if len(text) > 1000 or "```" in text or "<image" in text.lower():
        return ""
    body = text.rstrip(" \t\r\n。！？!?.,，~～")
    parts = re.split(r"[，。！？!?；;,\n]+", body)
    if len(parts) == 1:
        # Chinese prompts often use a space in place of punctuation.
        parts = re.split(r"\s+(?=[㐀-鿿])", body)
    tail = " ".join(parts[-1].split()).casefold()
    if len(parts) < 2 or len(body) - len(tail) < 5:
        return ""
    return tail if 3 <= len(tail) <= 24 and re.fullmatch(r"[㐀-鿿a-z '’]+", tail) else ""


def discoveries(events):
    """Anonymous leads. Openers, endings and follow-ups are distinct observations."""
    groups = {k: defaultdict(list) for k in ("opener", "ending", "followup")}
    previous, following = {}, {}
    for e in events:
        prev = previous.get(e.session)
        if prev is None and e.short and e.size <= 12:
            groups["opener"][e.short].append(e)
        if e.ending:
            groups["ending"][e.ending].append(e)
        if prev and timedelta(0) < e.at - prev.at <= timedelta(minutes=10):
            following[prev.source] = e.source
        if e.short and e.size <= 12:
            groups["followup"][e.short].append(e)
        previous[e.session] = e
    out = []
    for kind, clusters in groups.items():
        leads = []
        for rows in clusters.values():
            sessions = len({e.session for e in rows})
            days = len({e.day for e in rows})
            if sessions < 2 or days < 2 or len(rows) < 3:
                continue
            if kind == "ending" and len({e.exact for e in rows}) < 3:
                continue
            pairs = [e for e in rows if e.source in following]
            if kind == "followup" and len(pairs) < 2:
                continue
            samples = pairs if len(pairs) < 3 else [pairs[0], pairs[-1]]
            leads.append(dict(kind=kind, messages=len(rows), sessions=sessions, days=days,
                              refs=[rows[0].source, rows[-1].source], followedWithin10m=len(pairs),
                              examples=[[e.source, following[e.source]] for e in samples]))
        out.extend(sorted(leads, key=lambda x: (-x["sessions"], -x["days"], -x["messages"]))[:4])
    return out

MIN_MESSAGES, MIN_SESSIONS, MIN_DAYS = 100, 20, 10
LASTING_DAYS = 3      # A project counts once you came back to it on 3 days.
PASTE = 3000          # Longer messages are almost always pasted documents or logs.
AXES = (
    ("B", "蓝图", "J", "即兴"),
    ("T", "托付", "C", "把关"),
    ("F", "专一", "O", "乐团"),
    ("D", "深耕", "E", "探索"),
)
TYPES = {
    "BTFD": ("总建筑师", "图纸画清楚，交给信得过的搭档，一砖一瓦盖到完工。"),
    "BTFE": ("灵感策展人", "每个点子都写成完整的方案，放心交出去，一个接一个落地。"),
    "BTOD": ("总导演", "剧本写好，几位助手各演各的角色，一部戏拍到底。"),
    "BTOE": ("创业合伙人", "想法写成需求就分给不同助手，同时推着好几件新事往前走。"),
    "BCFD": ("精工匠人", "要求写在前面，每一步亲自过目，一件作品反复打磨。"),
    "BCFE": ("实验室研究员", "每个实验先写好方案，一步步验证，再换下一个课题。"),
    "BCOD": ("总工程师", "规格定清楚，分给不同助手，关键节点逐个验收。"),
    "BCOE": ("产品经理", "需求写得明白，验收不含糊，手上同时排着几条产品线。"),
    "JTFD": ("默契搭档", "话不用说满，一位老搭档就懂，一起把一件事做到底。"),
    "JTFE": ("冒险家", "想到就开，聊着就做，放手让 AI 带你去新地方。"),
    "JTOD": ("乐队主唱", "随口起个调，几位助手跟着和，一首歌越唱越完整。"),
    "JTOE": ("游牧黑客", "哪里有新题就去哪，换着助手即兴开工。"),
    "JCFD": ("打磨大师", "一句一句聊，一处一处看，在一件事上不放过细节。"),
    "JCFE": ("好奇侦探", "边问边查，每条线索都亲自核对，再追下一个谜。"),
    "JCOD": ("项目指挥官", "实时调度几位助手，盯着每一步，把大项目一点点推完。"),
    "JCOE": ("全能多面手", "手上题目多，助手也多，聊着推进，每样都亲自把关。"),
}


def size(text):
    """Chinese counts by character, other scripts by word."""
    return len(CJK.findall(text)) + len(WORD.findall(CJK.sub(" ", text)))


def clip(v):
    return max(0.0, min(1.0, v))


def axis(index, score, why, refs=()):
    left, lname, right, rname = AXES[index]
    if score is None:
        return {"letter": "-", "name": "", "score": None, "why": why, "refs": list(refs)}
    score = round(score)
    win = score >= 50
    return {"letter": left if win else right, "name": lname if win else rname, "score": score,
            "lean": "balanced" if 45 <= score <= 55 else "clear",
            "why": why, "refs": list(refs)}


def blueprint(events):
    sizes = [e.size for e in events]
    mid = median(sizes)
    long_share = sum(n >= 200 for n in sizes) / len(sizes)
    score = (clip(mid / 80) + clip(long_share / 0.3)) / 2 * 100
    longest = max(events, key=lambda e: e.size)
    return axis(0, score, {"medianChars": mid, "line": 80, "longShare": round(long_share, 3),
                           "longLine": 0.3}, [longest.source])


def trust(events):
    sessions = defaultdict(list)
    for e in events:
        sessions[e.session].append(e)
    total = len(sessions)
    go = [rows for rows in sessions.values() if any(e.go for e in rows)]
    check = [rows for rows in sessions.values() if any("执行与检查" in e.cues for e in rows)]
    g, c = len(go) / total, len(check) / total
    why = {"goSessions": len(go), "checkSessions": len(check), "sessions": total}
    if not go and not check:
        return axis(1, None, dict(why, missing="没有放行或检查类消息"))
    refs = [next(e.source for e in go[0] if e.go)] if go else []
    refs += [next(e.source for e in check[0] if "执行与检查" in e.cues)] if check else []
    return axis(1, g / (g + c) * 100, why, refs)


def partner(events):
    counts = Counter(e.name for e in events)
    top, n = counts.most_common(1)[0]
    share = n / len(events)
    why = {"top": top, "topShare": round(share, 3), "runtimes": len(counts),
           "shares": {k: round(v / len(events), 3) for k, v in counts.most_common(6)}}
    if len(counts) == 1:
        return axis(2, 100, dict(why, only=True))
    return axis(2, clip((share - 0.5) / 0.4) * 100, why)


def depth(events, ids):
    known = [e for e in events if e.project is not None]
    why = {"knownShare": round(len(known) / len(events), 3)}
    if len(known) * 2 < len(events):
        return axis(3, None, dict(why, missing="归类到项目的消息不到一半"))
    days, rows = defaultdict(set), defaultdict(int)
    for e in known:
        days[e.project].add(e.day)
        rows[e.project] += 1
    # Worktrees, scratch folders and one-off directories are usually touched on a day or two.
    lasting = [k for k, v in days.items() if len(v) >= LASTING_DAYS]
    if len(lasting) < 2:
        return axis(3, 100 if lasting else None, dict(why, lasting=len(lasting),
                    **({} if lasting else {"missing": "没有做过 3 天以上的项目"})))
    ranked = sorted(lasting, key=lambda k: rows[k], reverse=True)
    total = sum(rows[k] for k in lasting)
    top3 = sum(rows[k] for k in ranked[:3])
    ratio = top3 / total
    why.update(projects=len(days), lasting=len(lasting), top3=[ids[k] for k in ranked[:3]],
               top3Messages=top3, lastingMessages=total, top3Share=round(ratio, 3),
               topDays=len(days[ranked[0]]))
    return axis(3, clip((ratio - 0.3) / 0.5) * 100, why)


def persona(events, ids, stats):
    if (stats["messages"] < MIN_MESSAGES or stats["sessions"] < MIN_SESSIONS
            or stats["activeDays"] < MIN_DAYS):
        return {"skipped": f"样本不足：需要至少 {MIN_MESSAGES} 条消息、{MIN_SESSIONS} 场对话、"
                           f"{MIN_DAYS} 个活跃日。"}
    axes = [blueprint(events), trust(events), partner(events), depth(events, ids)]
    code = "".join(a["letter"] for a in axes)
    result = {"code": code, "axes": axes}
    if code in TYPES:
        result["name"], result["line"] = TYPES[code]
    return result


def streak(days, year):
    best = run = 0
    end = None
    for i, n in enumerate(days):
        run = run + 1 if n else 0
        if run > best:
            best, end = run, i
    if not best:
        return None
    from datetime import date
    last = date(year, 1, 1) + timedelta(end)
    return best, last - timedelta(best - 1), last


def records(events, ids, stats):
    """Candidate cards. The writer keeps the most personal 6 to 8 and checks each ref."""
    out = []

    def card(key, label, value, unit, refs, **extra):
        out.append(dict(key=key, label=label, value=value, unit=unit, refs=list(refs), **extra))

    first = events[0]
    card("firstMessage", "今年第一句", f"{first.at:%m-%d %H:%M}", "", [first.source],
         runtime=first.name)

    by_project = defaultdict(list)
    for e in events:
        # A bare "hi" does not count as working on a project.
        if e.project is not None and e.size > 2:
            by_project[e.project].append(e)
    if by_project:
        opener = min(by_project.values(), key=lambda rows: rows[0].at)
        card("firstProject", "第一个项目", ids[opener[0].project], "", [opener[0].source],
             date=opener[0].day.isoformat())
        steady = [r for r in by_project.values() if len({e.day for e in r}) >= 5] or list(by_project.values())
        span = max(steady, key=lambda r: ((r[-1].day - r[0].day).days, len(r)))
        card("longestProject", "陪你最久的项目", (span[-1].day - span[0].day).days + 1, "天",
             [span[0].source, span[-1].source], project=ids[span[0].project],
             activeDays=len({e.day for e in span}))
        gaps = []
        for rows in by_project.values():
            ds = sorted({e.day for e in rows})
            if len(ds) < LASTING_DAYS:
                continue
            for a, b in zip(ds, ds[1:]):
                gaps.append(((b - a).days, a, b, rows))
        if gaps:
            gap, a, b, rows = max(gaps, key=lambda g: g[0])
            if gap > 14:
                back = next(e for e in rows if e.day == b)
                card("comeback", "放下又捡起来", gap, "天", [back.source],
                     project=ids[rows[0].project], paused=a.isoformat(), resumed=b.isoformat())

    sessions = defaultdict(list)
    for e in events:
        sessions[e.session].append(e)
    longest = max(sessions.values(), key=len)
    hours = (longest[-1].at - longest[0].at).total_seconds() / 3600
    card("longestSession", "最长的一场对话", len(longest), "轮", [longest[0].source, longest[-1].source],
         hours=round(hours, 1), spanDays=(longest[-1].day - longest[0].day).days + 1,
         runtime=longest[0].name)

    peak = max(range(len(stats["days"])), key=lambda i: stats["days"][i])
    peak_day = next(e for e in events if e.at.timetuple().tm_yday - 1 == peak)
    card("busiestDay", "最投入的一天", stats["days"][peak], "条", [peak_day.source],
         date=peak_day.day.isoformat())

    run = streak(stats["days"], stats["year"])
    if run and run[0] >= 3:
        card("streak", "最长连续", run[0], "天", [], start=run[1].isoformat(), end=run[2].isoformat())

    hour = Counter(e.at.hour for e in events).most_common(1)[0]
    card("peakHour", "灵感时段", f"{hour[0]:02}:00", "", [], messages=hour[1])
    night = [e for e in events if e.at.hour < 5]
    if night:
        late = max(night, key=lambda e: (e.at.hour, e.at.minute))
        card("latest", "最晚的一次", f"{late.at:%H:%M}", "", [late.source], date=late.day.isoformat())

    typed = [e for e in events if e.size <= PASTE]
    pasted = len(events) - len(typed)
    if typed:
        big = max(typed, key=lambda e: e.size)
        card("longestMessage", "最长的一条", big.size, "字", [big.source], date=big.day.isoformat(),
             pastedOver=PASTE, pastedSkipped=pasted)

    shorts = defaultdict(list)
    for e in events:
        if e.short is not None:
            shorts[e.short].append(e)
    if shorts:
        top = max(shorts.values(), key=len)
        if len(top) > 1:
            card("catchphrase", "口头禅", len(top), "次", [top[0].source, top[-1].source],
                 sessions=len({e.session for e in top}))

    thanks = sum(e.thanks for e in events)
    if thanks:
        hits = [e for e in events if e.thanks]
        card("thanks", "感谢用语", thanks, "次", list(dict.fromkeys([hits[0].source, hits[-1].source])),
             messages=len(hits))
    stubborn = {e.session for e in events if "返工与反复" in e.cues}
    if stubborn:
        card("stubborn", "死磕指数", len(stubborn), "场",
             [next(e.source for e in events if "返工与反复" in e.cues)])
    return out


# Reference lines are starting points to calibrate against real yearbooks, not population
# statistics. A trait shows only when the person clears its line; strongest margins first.
TRAITS = (
    ("thanks", "爱说谢谢", "每 100 条消息里说谢谢、辛苦的次数", 3, "次"),
    ("night", "夜里灵感多", "晚上 10 点到凌晨 4 点发出的消息占比", 0.25, "%"),
    ("morning", "早起开工", "早上 5 点到 9 点发出的消息占比", 0.12, "%"),
    ("weekend", "周末也在做", "周六、周日发出的消息占比", 0.3, "%"),
    ("link", "随手甩链接", "带网页或文档链接的消息占比", 0.08, "%"),
    ("ask", "爱追问", "带问句的消息占比", 0.35, "%"),
    ("picture", "用图说话", "提到截图、图片的消息占比", 0.08, "%"),
    ("rule", "爱立规矩", "说「以后、每次、不要再、记住」这类定规则的消息占比", 0.06, "%"),
    ("english", "中英切换", "以英文为主的消息占比", 0.15, "%"),
    ("terse", "一句话指挥", "消息字数中位数（越短越突出）", 20, "字"),
    ("switch", "同一天换着用", "同一天用了两款以上助手的日子占比", 0.3, "%"),
    ("marathon", "长对话选手", "超过 50 轮的对话场数", 5, "场"),
)


def traits(events):
    n = len(events)
    days = defaultdict(set)
    for e in events:
        days[e.day].add(e.name)
    sessions = Counter(e.session for e in events)
    share = lambda f: sum(1 for e in events if f(e)) / n
    value = {
        "thanks": sum(e.thanks for e in events) / n * 100,
        "night": share(lambda e: e.at.hour >= 22 or e.at.hour < 4),
        "morning": share(lambda e: 5 <= e.at.hour < 9),
        "weekend": share(lambda e: e.at.weekday() >= 5),
        "link": share(lambda e: "link" in e.flags),
        "ask": share(lambda e: "ask" in e.flags),
        "picture": share(lambda e: "picture" in e.flags),
        "rule": share(lambda e: "rule" in e.flags),
        "english": share(lambda e: "english" in e.flags),
        "terse": median(e.size for e in events),
        "switch": sum(len(v) > 1 for v in days.values()) / len(days),
        "marathon": sum(c > 50 for c in sessions.values()),
    }
    out = []
    for key, name, what, line, unit in TRAITS:
        v = value[key]
        margin = (line / v if v else 0) if key == "terse" else (v / line if line else 0)
        if margin < 1:
            continue
        example = next((e.source for e in events if
                        (key in e.flags) or (key == "thanks" and e.thanks)), None)
        shown = round(v * 100) if unit == "%" else (round(v, 1) if key == "thanks" else round(v))
        out.append({"key": key, "name": name, "what": what, "value": shown, "unit": unit,
                    "line": round(line * 100) if unit == "%" else line,
                    "margin": round(margin, 2), "refs": [example] if example else []})
    return sorted(out, key=lambda x: -x["margin"])


def agents(events, ids):
    """Side-by-side work per assistant, only when at least two carry real weight."""
    rows = defaultdict(list)
    for e in events:
        rows[e.name].append(e)
    keep = {k: v for k, v in rows.items()
            if k != "Other" and (len(v) >= 50 or len(v) / len(events) >= 0.05)}
    if len(keep) < 2:
        return []
    work = {name: Counter(f[5:] for e in rs for f in e.flags if f.startswith("work:"))
            for name, rs in keep.items()}
    out = []
    for name, rs in sorted(keep.items(), key=lambda kv: -len(kv[1])):
        standout = []
        for key, (label, _) in WORK.items():
            n, share = work[name][key], work[name][key] / len(rs)
            elsewhere = max(work[o][key] / len(keep[o]) for o in keep if o != name)
            if n >= STANDOUT_MIN and share >= STANDOUT_RATIO * elsewhere:
                standout.append({
                    "key": key, "name": label, "messages": n, "share": round(share, 3),
                    "elsewhere": round(elsewhere, 3),
                    "ofAll": round(n / sum(work[o][key] for o in keep), 3),
                    "ref": next(e.source for e in rs if "work:" + key in e.flags)})
        standout.sort(key=lambda x: x["elsewhere"] - x["share"])
        sessions = defaultdict(list)
        for e in rs:
            sessions[e.session].append(e)
        check = sum(any("执行与检查" in e.cues for e in v) for v in sessions.values())
        go = sum(any(e.go for e in v) for v in sessions.values())
        projects = Counter(e.project for e in rs if e.project is not None)
        months = Counter(e.at.month for e in rs)
        out.append({
            "name": name, "messages": len(rs), "share": round(len(rs) / len(events), 3),
            "sessions": len(sessions), "activeDays": len({e.day for e in rs}),
            "first": rs[0].day.isoformat(), "last": rs[-1].day.isoformat(),
            "medianChars": median(e.size for e in rs),
            "turnsPerSession": round(len(rs) / len(sessions), 1),
            "checkShare": round(check / len(sessions), 3), "goShare": round(go / len(sessions), 3),
            "peakHour": Counter(e.at.hour for e in rs).most_common(1)[0][0],
            "busiestMonth": months.most_common(1)[0][0],
            "topProjects": [{"project": ids[k], "messages": n,
                             "ref": next(e.source for e in rs if e.project == k)}
                            for k, n in projects.most_common(3)],
            "standout": standout[:3],
            "refs": [rs[0].source, rs[-1].source],
        })
    days = defaultdict(set)
    for e in events:
        if e.name in keep:
            days[e.day].add(e.name)
    both = sum(len(v) > 1 for v in days.values())
    return {"agents": out, "sharedDays": both, "activeDays": len(days)}


def build(events, ids, stats):
    if not events:
        return {"persona": {"skipped": "没有有效记录。"}, "records": []}
    return {"rules": "references/persona.md", "persona": persona(events, ids, stats),
            "records": records(events, ids, stats), "traits": traits(events),
            "agents": agents(events, ids), "discoveries": discoveries(events)}
