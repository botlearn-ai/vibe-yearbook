#!/usr/bin/env python3
"""Turn persona.json into a private draft story for local review.

The draft resolves project names and short quotes from the same events files given to
analyze.py, in the same order. It stays in the private work folder. Read it, cut what
should not be shared, then render. It is a starting point, not a finished yearbook.
"""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from persona import last_clause  # noqa: E402
from render import SENSITIVE  # noqa: E402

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
        if quote and key in ("opener", "ending", "followup", "catchphrase", "firstMessage") and len(quote) <= 16:
            ch["headline"] = quote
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
        page("firstMessage", "今年第一句", f"你先找了 {c['runtime']}。", c["value"][6:],
             f"{day(r['ts'][:10])}，你给 {c['runtime']} 发了今年的第一条消息。",
             f"第一条消息发给了 {c['runtime']}。", session_facts(c["refs"][0]), q)
    if "comeback" in cards:
        c = cards["comeback"]
        page("comeback", "隔了多久又回来做", f"你又开始做「{label(c['project'])}」了。", f"{c['value']} 天",
             f"{day(c['paused'])}聊完这个项目，下一次再提起是 {day(c['resumed'])}。",
             f"两次对话相隔 {c['value']} 天。", session_facts(c["refs"][0]))
    if "longestProject" in cards:
        c = cards["longestProject"]
        page("longestProject", "陪你最久的项目", f"你和 AI 聊「{label(c['project'])}」聊了多久？", f"{c['value']} 天",
             f"从第一次聊到最后一次，一共跨了 {c['value']} 天。其中有 {c['activeDays']} 天，你跟 AI 聊过这个项目。",
             f"有 {c['activeDays']} 天聊过这个项目。", session_facts(c["refs"][0]) + session_facts(c["refs"][-1], 2))
    if "streak" in cards:
        c = cards["streak"]
        page("streak", "连续使用 AI 最久", "这段时间，你每天都跟 AI 聊。", f"{c['value']} 天",
             f"从 {day(c['start'])}到{day(c['end'])}，你每天都给 AI 发过消息。", f"{c['start']} 到 {c['end']}。",
             [(c["start"], "连续的第一天。"), (c["end"], "连续的最后一天。")])
    if "longestSession" in cards:
        c = cards["longestSession"]
        span = f"前后跨了 {c['spanDays']} 天" if c["spanDays"] > 1 else f"首尾两条消息相隔 {c['hours']:g} 小时"
        page("longestSession", "最长的一场对话", f"你和 {c['runtime']} 聊了 {c['value']} 轮。", f"{c['value']} 轮",
             f"这场对话{span}。", f"{c['value']} 轮，{span}。", session_facts(c["refs"][0]))
    if "busiestDay" in cards:
        c = cards["busiestDay"]
        page("busiestDay", "给 AI 发消息最多的一天", f"{day(c['date'])}，你在忙什么？", f"{c['value']} 条",
             f"这一天，你一共给 AI 发了 {c['value']} 条消息。", f"{c['date']} 共 {c['value']} 条。", session_facts(c["refs"][0]))
    if "latest" in cards:
        c = cards["latest"]
        r = row(c["refs"][0])
        tool = r["runtime"] if r else "AI"
        page("latest", "最晚的一条消息", f"那天凌晨，你还在跟 {tool} 聊。", c["value"],
             f"{day(c['date'])}凌晨，你给 {tool} 发了一条消息。", f"{c['date']} {c['value']}。",
             session_facts(c["refs"][0]), clean(r and r["text"], 40))
    if "peakHour" in cards:
        c = cards["peakHour"]
        end_hour = (int(c["value"][:2]) + 1) % 24
        page("peakHour", "发消息最多的时段", f"这一小时里，你发过 {c['messages']} 条消息。", c["value"],
             f"把每天 {c['value']} 到 {end_hour:02}:00 的消息加起来，这个时段最多。", f"全年 {c['messages']} 条。", [])

    # Start with a scene the editor can verify. Private drafts never opt quotes into posters.
    discoveries = data.get("discoveries", [])
    chosen = set()
    for lead in discoveries:
        kind = lead["kind"]
        if kind in chosen or kind not in ("opener", "ending", "followup"):
            continue
        examples = [row(ref) for ref in lead["refs"]]
        if not all(examples):
            continue
        first = examples[0]["text"]
        phrase = last_clause(first) if kind == "ending" else " ".join(first.split())
        if not 2 <= len(phrase) <= 16 or not clean(phrase, 16) or any(
                ch.get("quote", "").casefold() == phrase.casefold() for ch in chapters):
            continue
        n = lead["messages"]
        if kind == "opener":
            section, title, value = "你的开场白", "你习惯这样开场。", f"{n} 场"
            detail = f"{n} 场对话以这句话开头，分布在 {lead['days']} 天。"
        elif kind == "ending":
            section, title, value = "藏在长句里的口头禅", "你常用这句话收尾。", f"{n} 条"
            detail = f"{lead['sessions']} 场对话里，有 {n} 条消息以这个短句结尾。"
        else:
            if not re.fullmatch(r"好了|可以了|就这样|收工[了啦]?|搞定[了啦]?|晚安|done|all done", phrase, re.I):
                continue
            section, title, value = "说完这句话以后", "说完这句，你有时还会接着聊。", f"{lead['followedWithin10m']} 次"
            detail = f"你单独发过 {n} 次「{phrase}」，其中 {lead['followedWithin10m']} 次，没过十分钟你就接着聊了。"
            examples = [row(ref) for pair in lead["examples"] for ref in pair]
        facts = [(e["ts"][:10], clean(e["text"], 110) or detail) for e in examples if e]
        page(kind, section, title, value, detail, detail, facts, phrase)
        chapters[-1]["shareDefault"] = False
        chosen.add(kind)

    if not chosen and "catchphrase" in cards:
        card = cards["catchphrase"]
        r = row(card["refs"][0])
        word = " ".join(r["text"].split()) if r else ""
        if 2 <= len(word) <= 12 and clean(word, 12):
            n = card["value"]
            page("catchphrase", "你说得最多的话", f"你单独发过「{word}」{n} 次。", f"{n} 次",
                 f"这句话出现在 {card['sessions']} 场对话里。", f"「{word}」{n} 次。",
                 [(r["ts"][:10], f"第一次说「{word}」。")], word)
            chapters[-1]["shareDefault"] = False

    team = data.get("agents") or {}
    if team:
        crew = team["agents"]
        chapters.append({
            "section": "不同 AI 的分工", "art": "agents", "mood": "drive",
            "title": f"你用过 {len(crew)} 款 AI。",
            "body": (f"你有 {team['activeDays']} 天跟 AI 聊过天，其中有 {team['sharedDays']} 天用过不止一款 AI。"
                     + "".join(f"你发给 {x['name']} 的消息里，有 {x['standout'][0]['messages']} 条提到了「{x['standout'][0]['name']}」。"
                               for x in crew[:2] if x.get("standout")))[:240],
            "items": [{"name": x["name"][:32], "value": pct(x["share"]),
                       "detail": (f"{x['messages']:,} 条、{x['sessions']} 场对话、{x['activeDays']} 个活跃日。"
                                  + (f"最多的是「{label(x['topProjects'][0]['project'])}」。" if x["topProjects"] else ""))[:140]}
                      for x in crew[:6]],
            "evidence": [{"date": x["first"], "fact": f"第一次用 {x['name']}。"[:220]} for x in crew[:6]]})
    if not chosen and "stubborn" in cards:
        c = cards["stubborn"]
        r = row(c["refs"][0])
        page("stubborn", "让 AI 反复修改", "你请 AI 再改一版。", f"{c['value']} 场",
             "你用过「不对」「重来」或「再改」这样的说法。", f"{c['value']} 场对话里出现了「不对、重来、再改」这类话。",
             [(r["ts"][:10], "第一次在对话里说「不对、重来」这类话。")] if r else [], clean(r and r["text"], 60))

    draft = {
        "title": f"我的 {year}\nAI 年度回忆录", "subtitle": "今年你用 AI 做了哪些事？",
        "scope": (f"{year} 年按 UTC+8 统计，本机 {len(stats['runtimes'])} 款助手共 {stats['messages']:,} 条本人消息、"
                  f"{stats['sessions']:,} 场对话、{stats['activeDays']} 个活跃日。数据卡按 references/persona.md 计算，"
                  "未读 AI 回复。这是自动生成的待审草稿。")[:700],
        "closing": "明年见。", "takeaway": "还记得今年第一次找 AI 帮忙是为了什么吗？",
        "chapters": chapters}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(chapters)} 章草稿：{a.out}")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")  # Few Windows code pages can encode Chinese.
    main()
