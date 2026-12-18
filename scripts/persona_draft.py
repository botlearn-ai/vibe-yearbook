#!/usr/bin/env python3
"""Turn persona.json into a private draft story for local review.

The draft resolves project names and short quotes from the same events files given to
analyze.py, in the same order. It stays in the private work folder. Read it, cut what
should not be shared, then render. It is a starting point, not a finished yearbook.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render import SENSITIVE  # noqa: E402

LEAN = {"B": "你习惯一次把要求写全。", "J": "你习惯边聊边定，一句一句往前推。",
        "T": "给了方向，你就放手让它跑。", "C": "你习惯一步步看结果，再往下走。",
        "F": "你认准了一位搭档。", "O": "几位助手你都用得顺手，各有分工。",
        "D": "认准的事，你会做到底。", "E": "你喜欢多开新题，广泛地试。"}
NAMES = {"B": "蓝图", "J": "即兴", "T": "托付", "C": "把关", "F": "专一", "O": "乐团", "D": "深耕", "E": "探索"}
PAIRS = ("BJ", "TC", "FO", "DE")


def lines(paths):
    table = {}
    for i, path in enumerate(paths, 1):
        with path.open(encoding="utf-8-sig") as f:
            for n, line in enumerate(f, 1):
                table[f"F{i}:L{n}"] = line
    return lambda ref: json.loads(table[ref]) if ref in table else None


def clean(text, cap):
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text or SENSITIVE.search(text) or "\n" in text:
        return ""
    return text if len(text) <= cap else text[:cap - 1] + "…"


def pct(x):
    return f"{round(x * 100)}%"


def why(axis, label):
    w, letter = axis["why"], axis["letter"]
    if letter == "-":
        return f"这一项没法判定：{w.get('missing', '数据不够')}。"
    if letter in "BJ":
        text = (f"你的消息中位数是 {w['medianChars']:g} 个字，判定线是 80；"
                f"超过 200 字的长消息占 {pct(w['longShare'])}。")
    elif letter in "TC":
        text = (f"{w['sessions']} 场对话里，{w['goSessions']} 场你说过「继续」这类放行的话，"
                f"{w['checkSessions']} 场里你要过测试、截图或验收。")
    elif letter in "FO":
        text = "、".join(f"{k} 占 {pct(v)}" for k, v in w["shares"].items()) + "。"
        if w.get("only"):
            text = f"全年只用了 {w['top']}。"
    else:
        names = "、".join(label(p) for p in w.get("top3", []))
        text = (f"做过 3 天以上的项目有 {w['lasting']} 个，最常做的三个（{names}）"
                f"占了其中 {pct(w['top3Share'])} 的消息。") if "top3" in w else "全年只有一个持续的项目。"
    pair = next(p for p in PAIRS if letter in p)
    if axis.get("lean") == "balanced":
        return text + f"两种方式用得差不多，略偏{NAMES[letter]}。"
    return text + LEAN[letter]


def main():
    ap = argparse.ArgumentParser(description="从 persona.json 生成待审的私有草稿")
    ap.add_argument("--analysis", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("files", type=Path, nargs="+", help="与 analyze 相同顺序的 events.jsonl")
    a = ap.parse_args()
    data = json.loads((a.analysis / "persona.json").read_text(encoding="utf-8"))
    stats = json.loads((a.analysis / "stats.json").read_text(encoding="utf-8"))
    row = lines(a.files)
    year = stats["year"]
    owners = {}

    def remember(card):
        for key in ("project",):
            if key in card and card["refs"]:
                r = row(card["refs"][0])
                if r:
                    owners[card[key]] = r["project"]
    for card in data["records"]:
        if card["key"] == "firstProject" and card["refs"]:
            r = row(card["refs"][0])
            owners[card["value"]] = r["project"] if r else card["value"]
        remember(card)
    # Map the persona's top projects through the session index, which lists refs per project.
    sessions = [json.loads(x) for x in (a.analysis / "sessions.jsonl").read_text(encoding="utf-8").splitlines() if x]
    for s in sessions:
        for pid in s["projects"]:
            if pid not in owners and len(s["projects"]) == 1:
                r = row(s["refs"][0])
                if r:
                    owners[pid] = r["project"]
    label = lambda pid: owners.get(pid, pid)

    chapters = []
    cards = {c["key"]: c for c in data["records"]}
    day = lambda d: f"{int(d[5:7])} 月 {int(d[8:10])} 日"

    def page(key, section, title, value, body, detail, facts, quote="", note=""):
        ch = {"section": section, "art": "stat", "mood": ("drive", "quiet", "lift")[len(chapters) % 3],
              "title": title[:54], "body": body[:240],
              "items": [{"name": section[:32], "value": value[:16], "detail": detail[:140]}],
              "evidence": [{"date": d, "fact": f[:220]} for d, f in facts if d and d.startswith(str(year))]
              or [{"date": stats["last"], "fact": "统计截止日。"}]}
        if quote:
            ch["quote"] = quote[:80]
        if note:
            ch["note"] = note[:240]
        chapters.append(ch)

    def session_facts(ref, n=4):
        """The writer replaces these with what happened; here, the person's own first lines."""
        r = row(ref)
        if not r:
            return []
        same = [x for x in (row(k) for k in sorted_refs.get(r["session"], [])) if x]
        return [(x["ts"][:10], "你说：" + (clean(x["text"], 80) or "（内容含敏感信息，已省略）")) for x in same[:n]]

    sorted_refs = {}
    for s in sessions:
        r = row(s["refs"][0])
        if r:
            sorted_refs[r["session"]] = s["refs"]

    if "firstMessage" in cards:
        c = cards["firstMessage"]
        r = row(c["refs"][0])
        q = clean(r and r["text"], 60)
        page("firstMessage", "今年第一句", f"{day(r['ts'][:10])}，\n你的第一句话", c["value"][6:],
             f"今年第一场对话在 {day(r['ts'][:10])} {c['value'][6:]}，你找的是 {c['runtime']}。", 
             f"你对 {c['runtime']} 说的第一句" + (f"：{q}" if q else "。"), session_facts(c["refs"][0]), q)
    if "comeback" in cards:
        c = cards["comeback"]
        page("comeback", "放下又捡起来", f"隔了 {c['value']} 天，\n你回到了「{label(c['project'])}」", f"{c['value']} 天",
             f"{day(c['paused'])}之后，「{label(c['project'])}」放了 {c['value']} 天，{day(c['resumed'])}你又回来了。",
             f"{c['paused']} 到 {c['resumed']} 之间没有碰它。", session_facts(c["refs"][0]))
    if "longestProject" in cards:
        c = cards["longestProject"]
        page("longestProject", "陪你最久的项目", f"「{label(c['project'])}」陪了你 {c['value']} 天", f"{c['value']} 天",
             f"「{label(c['project'])}」从第一次到最后一次跨了 {c['value']} 天，其中 {c['activeDays']} 天你在做。",
             f"跨 {c['value']} 天，活跃 {c['activeDays']} 天。", session_facts(c["refs"][0]) + session_facts(c["refs"][-1], 2))
    if "streak" in cards:
        c = cards["streak"]
        page("streak", "最长连续", f"你连着 {c['value']} 天\n没有停下", f"{c['value']} 天",
             f"{day(c['start'])}到{day(c['end'])}，每天都有对话。", f"{c['start']} 到 {c['end']}。",
             [(c["start"], "连续的第一天。"), (c["end"], "连续的最后一天。")])
    if "longestSession" in cards:
        c = cards["longestSession"]
        span = f"前后跨了 {c['spanDays']} 天" if c["spanDays"] > 1 else f"前后 {c['hours']:g} 小时"
        page("longestSession", "最长的一场对话", f"{c['value']} 轮，\n你们一直聊到做完", f"{c['value']} 轮",
             f"和 {c['runtime']} 来回 {c['value']} 轮，{span}。", f"{c['value']} 轮，{span}。", session_facts(c["refs"][0]))
    if "busiestDay" in cards:
        c = cards["busiestDay"]
        page("busiestDay", "最投入的一天", f"{day(c['date'])}，\n你发了 {c['value']} 条", f"{c['value']} 条",
             f"{day(c['date'])}是你这一年发消息最多的一天。", f"{c['date']} 共 {c['value']} 条。", session_facts(c["refs"][0]))
    if "latest" in cards:
        c = cards["latest"]
        page("latest", "最晚的一次", f"凌晨 {c['value']}，\n你还在做", c["value"],
             f"{day(c['date'])}凌晨 {c['value']}，是你这一年最晚的一条消息。", f"{c['date']} {c['value']}。",
             session_facts(c["refs"][0]))
    if "peakHour" in cards:
        c = cards["peakHour"]
        page("peakHour", "灵感时段", f"{c['value']}，\n是你最常开口的时候", c["value"],
             f"一天里你在 {c['value']} 这一小时发得最多，全年 {c['messages']} 条。", f"全年 {c['messages']} 条。", [])

    # Most repeated short whole messages, stated outright.
    shorts, first_seen = Counter(), {}
    for f in a.files:
        for line in f.open(encoding="utf-8-sig"):
            r = json.loads(line)
            if not r["ts"].startswith(str(year)):
                continue
            t = re.sub(r"\s+", " ", r["text"]).strip()
            if 2 <= len(t) <= 12 and not SENSITIVE.search(t):
                shorts[t.casefold()] += 1
                first_seen.setdefault(t.casefold(), (t, r["ts"][:10]))
    top = [k for k, n in shorts.most_common(5) if n > 1]
    if top:
        word, n = first_seen[top[0]][0], shorts[top[0]]
        rest = "、".join(f"「{first_seen[k][0]}」" for k in top[1:])
        page("catchphrase", "你说得最多的话", f"「{word}」，\n你说了 {n} 次", f"{n} 次",
             f"这一年你对 AI 说得最多的是「{word}」。" + (f"排在后面的是{rest}。" if rest else ""),
             f"「{word}」{n} 次。", [(first_seen[top[0]][1], f"第一次说「{word}」。")], word,
             "只统计 12 个字以内、整条一模一样的消息。")

    for t in data.get("traits", [])[:3]:
        value = f"{t['value']}{'%' if t['unit'] == '%' else ' ' + t['unit']}"
        page(t["key"], "你的特别之处", f"{t['name']}", value, f"{t['what']}是 {value}，参考线是 {t['line']}{'%' if t['unit'] == '%' else ' ' + t['unit']}。",
             f"{t['what']}：{value}。", [], "", "参考线是初始值，不是和别人比出来的。")
    team = data.get("agents") or {}
    if team:
        crew = team["agents"]
        names = "、".join(x["name"] for x in crew)
        chapters.append({
            "section": "我和几位助手", "art": "agents", "mood": "drive",
            "title": f"{len(crew)} 位助手，\n各有各的活儿"[:54],
            "body": (f"{names}都在用。{team['activeDays']} 个活跃日里，有 {team['sharedDays']} 天不止一位在线。"
                     + "".join(f"{x['name']} 接了 {pct(x['share'])}。" for x in crew))[:240],
            "items": [{"name": x["name"][:32], "value": pct(x["share"]),
                       "detail": (f"{x['messages']:,} 条、{x['sessions']} 场对话、{x['activeDays']} 个活跃日。"
                                  + (f"最多的是「{label(x['topProjects'][0]['project'])}」。" if x["topProjects"] else ""))[:140]}
                      for x in crew[:6]],
            "evidence": [{"date": x["first"], "fact": f"第一次用 {x['name']}。"[:220]} for x in crew[:6]]})
        for x in crew:
            tops = "、".join(f"「{label(t['project'])}」{t['messages']} 条" for t in x["topProjects"])
            page(x["name"], x["name"], f"{x['name']}，\n你交给它的活儿", pct(x["share"]),
                 (f"在 {x['name']} 这里，你最常做的是{tops}。消息中位数 {x['medianChars']:g} 个字，"
                  f"平均一场 {x['turnsPerSession']:g} 轮，{pct(x['checkShare'])} 的对话里你要过测试、截图或验收。"),
                 f"{x['messages']:,} 条，{x['first']} 到 {x['last']}。",
                 session_facts(x["topProjects"][0]["ref"], 3) if x["topProjects"] else [])
    if "stubborn" in cards:
        c = cards["stubborn"]
        r = row(c["refs"][0])
        page("stubborn", "死磕指数", f"{c['value']} 场对话，\n你没让问题糊弄过去", f"{c['value']} 场",
             "不对就说不对，一直改到对为止。", f"{c['value']} 场对话里出现了「不对、重来、再改」这类话。",
             [(r["ts"][:10], "第一次在对话里说「不对、重来」这类话。")] if r else [], clean(r and r["text"], 60))

    p = data["persona"]
    if "code" in p:
        chapters.append({
            "section": f"我的 {year} Vibe Coding 人格", "art": "persona", "mood": "lift",
            "title": f"我的 {year} Vibe Coding 人格\n{p.get('name', '还没定型')}",
            "body": (p.get("line", "有一条轴的数据不够，先不下结论。") + "点开看看，四个字母各是怎么来的。")[:240],
            "persona": {"code": p["code"], "name": p.get("name", "待定"), "line": p.get("line", "数据不够判定全部四条轴。")},
            "items": [{"name": (f"{x['letter']} {x['name']} · {x['score']} 分" if x["score"] is not None
                                else f"{PAIRS[i][0]}/{PAIRS[i][1]} · 未判定"),
                       "detail": why(x, label)[:140]} for i, x in enumerate(p["axes"])],
            "evidence": [{"date": stats["first"], "fact": "统计从这一天的第一条记录开始。"},
                         {"date": stats["last"], "fact": "统计到这一天的最后一条记录。"}],
            "note": "判定线是初始值。四条轴都只用本人消息的统计，没有读 AI 的回复。"})

    draft = {
        "title": f"我的 {year}\nVibe Coding 年度总结", "subtitle": "这一年我和 AI 一起做了哪些事。每一个数字，都对应一段真实的对话。",
        "scope": (f"{year} 年按 UTC+8 统计，本机 {len(stats['runtimes'])} 款助手共 {stats['messages']:,} 条本人消息、"
                  f"{stats['sessions']:,} 场对话、{stats['activeDays']} 个活跃日。人格与数据卡按 references/persona.md 计算，"
                  "未读 AI 回复。这是自动生成的待审草稿。")[:700],
        "closing": "明年见。", "takeaway": "数字只是入口。点开每一页，看看它说得对不对。",
        "chapters": chapters}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(chapters)} 章草稿：{a.out}")


if __name__ == "__main__":
    main()
