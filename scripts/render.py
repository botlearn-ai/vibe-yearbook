#!/usr/bin/env python3
"""Validate the public projection and write a self-contained offline album."""
import argparse
import calendar
import datetime as dt
import json
from pathlib import Path
import re
from analyze import KNOWN

SENSITIVE = re.compile(
    r"(?i)(?:https?://|file://|/Users/|/home/|[a-z]:[\\/]Users[\\/]|"
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|"
    r"\b(?:sk-|ghp_|github_pat_|xox[baprs]-|AKIA)[A-Za-z0-9_-]{10,}|"
    r"bearer\s+[a-z0-9._-]{8,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?:password|api[_-]?key|secret|token)\s*[=:]\s*\S{4,}|"
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b)"
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def count(v, limit=10**10):
    require(type(v) is int and 0 <= v <= limit, "统计字段应为非负整数")
    return v


def validate_stats(s):
    require(isinstance(s, dict), "缺少统计对象")
    year = count(s["year"], 9999)
    require(year > 0, "年份错误")
    start = dt.date(year, 1, 1)
    ds = [count(n) for n in s["days"]]
    require(len(ds) == 365 + int(calendar.isleap(year)), "日历长度与年份不符")
    total = count(s["messages"])
    active = count(s["activeDays"])
    require(total > 0 and total == sum(ds), "没有可用记录或每日合计不符")
    require(active == sum(n > 0 for n in ds), "活跃日不符")
    require(0 < count(s["sessions"]) <= total, "会话数不符")
    require(count(s["devices"]) <= total, "设备数不符")
    used = [start + dt.timedelta(i) for i, n in enumerate(ds) if n]
    require(s["first"] == str(used[0]) and s["last"] == str(used[-1]), "首末日期不符")
    allowed = set(KNOWN) | {"Other"}
    rr, mm = s["runtimes"], s["monthly"]
    require(set(rr) == set(mm) and set(rr) <= allowed, "未知的助手名称需在统计时归类")
    for k, row in mm.items():
        require(len(row) == 12 and sum(count(n) for n in row) == count(rr[k]), "助手分项不符")
    for m in range(12):
        expected = sum(n for i, n in enumerate(ds) if (start + dt.timedelta(i)).month == m+1)
        require(sum(row[m] for row in mm.values()) == expected, "月份分项不符")
    return {k: s[k] for k in ("year", "messages", "activeDays", "days", "sessions",
                              "devices", "runtimes", "monthly", "first", "last")}


def field(d, key, cap, optional=False):
    v = d.get(key, "") if optional else d[key]
    require(isinstance(v, str) and len(v.strip()) <= cap and (optional or v.strip()),
            f"{key} 为空或过长，上限 {cap} 字符")
    require(not SENSITIVE.search(v), f"{key} 可能包含私人信息，请改写后再生成")
    return v.strip()


def validate_story(story, year):
    require(isinstance(story, dict), "故事应为 JSON 对象")
    result = {k: field(story, k, cap) for k, cap in (
        ("title", 54), ("subtitle", 200), ("scope", 700), ("closing", 54), ("takeaway", 200))}
    result["sticker"] = field(story, "sticker", 10, True)
    result["demo"] = story.get("demo") is True
    chapters = story["chapters"]
    require(isinstance(chapters, list) and 0 < len(chapters) <= 60, "需要 1 至 60 页真实故事")
    result["chapters"] = []
    for c in chapters:
        require(isinstance(c, dict) and count(c["part"], 5) > 0, "part 应为 1 至 5")
        p = {"part": c["part"], "title": field(c, "title", 54), "body": field(c, "body", 240),
             "quote": field(c, "quote", 80, True), "note": field(c, "note", 240, True)}
        p["art"] = c.get("art") or ("calendar", "voice", "mix", "ticket", "record")[p["part"]-1]
        require(p["art"] in ("calendar", "voice", "mix", "ticket", "record"), "art 图形名称不支持")
        require(isinstance(c["evidence"], list) and 1 <= len(c["evidence"]) <= 16, "每一页都要有带日期的依据")
        p["evidence"] = []
        for e in c["evidence"]:
            date = dt.date.fromisoformat(e["date"])
            require(date.year == year and str(date) == e["date"], "证据日期与报告年份不符")
            p["evidence"].append({"date": str(date), "fact": field(e, "fact", 220)})
        result["chapters"].append(p)
    return result


def main():
    ap = argparse.ArgumentParser(description="用核实过的成稿和汇总数据生成一份离线网页")
    for name in ("stats", "story", "out"):
        ap.add_argument("--"+name, type=Path, required=True)
    a = ap.parse_args()
    try:
        require(a.out.suffix.lower() == ".html", "输出文件需要 .html 扩展名")
        stats = validate_stats(json.loads(a.stats.read_text(encoding="utf-8-sig")))
        story = validate_story(json.loads(a.story.read_text(encoding="utf-8-sig")), stats["year"])
        template = (Path(__file__).resolve().parent.parent / "assets" / "album.html").read_text(encoding="utf-8")
        data = json.dumps([stats, story], ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        data = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
        require(template.count("__ALBUM_DATA__") == 1, "模板不完整")
        html = template.replace("__ALBUM_DATA__", data)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        with a.out.open("x", encoding="utf-8", newline="\n") as f:
            f.write(html)
        print(f'{len(story["chapters"])+2} 页，{stats["activeDays"]} 个活跃日。{a.out}')
    except FileExistsError:
        ap.error("文件已存在，请换个文件名，保留原有作品")
    except (ValueError, TypeError, KeyError, OSError, AttributeError, OverflowError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
