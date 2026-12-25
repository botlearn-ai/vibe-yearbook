#!/usr/bin/env python3
"""Validate the public projection and write a self-contained offline yearbook."""
import argparse
import base64
import binascii
import calendar
from decimal import Decimal, ROUND_HALF_UP
import datetime as dt
import hashlib
import json
import os
from html.parser import HTMLParser
from pathlib import Path
import re
import sys
import usage
from price_data import CNY_PER_USD, FX_DAY
from analyze import KNOWN
from music import mp3_payload

ASSETS = Path(__file__).resolve().parent.parent / "assets"
THEMES = ("show", "fieldnotes", "album", "atlas")
MARKER = "__YEARBOOK_DATA__"
CSP = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:; connect-src 'none'; base-uri 'none'; form-action 'none'; object-src 'none'">"""
SENSITIVE = re.compile(
    r"(?i)(?:AIza[0-9A-Za-z_-]{35}|https?://|file://|/Users/|/home/|[a-z]:[\\/]Users[\\/]|"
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
    result = {k: s[k] for k in ("year", "messages", "activeDays", "days", "sessions",
                              "devices", "runtimes", "monthly", "first", "last")}
    if "tokens" in s:
        result["tokens"] = usage.public(s["tokens"], year)
    return result


def field(d, key, cap, optional=False):
    v = d.get(key, "") if optional else d[key]
    require(isinstance(v, str) and len(v.strip()) <= cap and (optional or v.strip()),
            f"{key} 为空或过长，上限 {cap} 字符")
    require(not SENSITIVE.search(v), f"{key} 可能包含私人信息，请改写后再生成")
    return v.strip()


PHOTO = re.compile(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/]+={0,2})")
MAGIC = {"png": (b"\x89PNG\r\n\x1a\n",), "jpeg": (b"\xff\xd8\xff",), "webp": (b"RIFF",)}
PHOTO_BYTES = 512 * 1024


def validate_epithet(v):
    """A two-language yearly title earned from dated actions, not a personality type."""
    require(isinstance(v, dict), "epithet 应为对象，含 zh、en、why")
    zh, en, why = field(v, "zh", 6), field(v, "en", 40), field(v, "why", 60)
    require(2 <= len(zh) and not re.search(r"\s", zh), "epithet.zh 应为 2 至 6 个字，不含空格")
    words = en.split()
    require(2 <= len(words) <= 4 and re.fullmatch(r"[A-Za-z][A-Za-z'’.&-]*(?: [A-Za-z'’.&-]+)*", " ".join(words)),
            "epithet.en 应为 2 至 4 个英文单词")
    return {"zh": zh, "en": " ".join(words), "why": why}


def validate_owner(v):
    """The person's own name, role and photo. Photos stay inline as small data URLs."""
    require(isinstance(v, dict), "owner 应为对象，含 name，可选 role、photo")
    owner = {"name": field(v, "name", 16), "role": field(v, "role", 24, True)}
    photo = v.get("photo", "")
    require(isinstance(photo, str), "owner.photo 应为 data: 图片地址")
    if photo:
        m = PHOTO.fullmatch(photo.strip())
        require(m, "owner.photo 只接受 PNG、JPEG 或 WebP 的 base64 data: 地址，不接受链接或本地路径")
        try:
            raw = base64.b64decode(m[2], validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("owner.photo 的 base64 无效")
        require(len(raw) <= PHOTO_BYTES, "owner.photo 应小于 512 KiB，先裁成方形小图")
        require(raw.startswith(MAGIC[m[1]]) and (m[1] != "webp" or raw[8:12] == b"WEBP"),
                "owner.photo 的内容与声明的图片格式不符")
        owner["photo"] = photo.strip()
    return owner


def day(v, year, key):
    require(isinstance(v, str), f"{key} 应为 YYYY-MM-DD")
    date = dt.date.fromisoformat(v)
    require(date.year == year and str(date) == v, f"{key} 与报告年份不符")
    return v


def validate_growth(rows, year, dates):
    """Early-versus-late pairs, each tied to two dated pieces of evidence on the same page."""
    require(isinstance(rows, list) and 3 <= len(rows) <= 4, "成长页需要 3 至 4 组对照")
    out = []
    for r in rows:
        require(isinstance(r, dict), "成长对照应为对象")
        one = {"area": field(r, "area", 8), "before": field(r, "before", 40), "after": field(r, "after", 40),
               "since": day(r.get("since"), year, "since"), "until": day(r.get("until"), year, "until")}
        require(one["since"] < one["until"], "成长对照的 since 应早于 until")
        require(one["since"] in dates and one["until"] in dates, "成长对照的两个日期都要出现在本页 evidence 里")
        out.append(one)
    return out


def validate_promises(rows, year, dates):
    """Plans the person said in their own words, kept for next year's check, never predictions."""
    require(isinstance(rows, list) and 1 <= len(rows) <= 5, "展望页需要 1 至 5 件本人说过的打算")
    out = []
    for r in rows:
        require(isinstance(r, dict), "展望条目应为对象")
        one = {"text": field(r, "text", 40), "date": day(r.get("date"), year, "date")}
        require(one["date"] in dates, "每件打算的日期都要出现在本页 evidence 里")
        out.append(one)
    return out


def validate_story(story, year):
    require(isinstance(story, dict), "故事应为 JSON 对象")
    result = {k: field(story, k, cap) for k, cap in (
        ("title", 54), ("subtitle", 200), ("scope", 700), ("closing", 54), ("takeaway", 200))}
    result["theme"] = field(story, "theme", 64, True)
    result["tagline"] = field(story, "tagline", 120, True)
    if "posterLine" in story:
        result["posterLine"] = field(story, "posterLine", 26)
    if "displayName" in story:
        result["displayName"] = field(story, "displayName", 18, True)
    result["sticker"] = field(story, "sticker", 10, True)
    result["track"] = field(story, "track", 24, True)
    result["cover"] = field(story, "cover", 20, True)
    require(result["cover"] in ("", "record", "folio", "calendar", "mix"), "封面类型无效")
    result["demo"] = story.get("demo") is True
    if "epithet" in story:
        result["epithet"] = validate_epithet(story["epithet"])
    if "owner" in story:
        result["owner"] = validate_owner(story["owner"])
    if "figures" in story:
        figs = story["figures"]
        require(isinstance(figs, list) and 1 <= len(figs) <= 3, "figures 应有 1 至 3 个数字")
        require(all(isinstance(f, dict) for f in figs), "figures 每项应为对象，含 value 和 label")
        result["figures"] = [{"value": field(f, "value", 10), "label": field(f, "label", 10)} for f in figs]
    chapters = story["chapters"]
    require(isinstance(chapters, list) and 0 < len(chapters) <= 60, "需要 1 至 60 章故事")
    result["chapters"] = []
    for number, c in enumerate(chapters, 1):
        require(isinstance(c, dict), f"第 {number} 章应为 JSON 对象")
        for key in ("title", "body", "evidence"):
            require(key in c, f"第 {number} 章缺少 {key}，请补齐后重新校验")
        p = {"title": field(c, "title", 54), "body": field(c, "body", 240),
             "quote": field(c, "quote", 80, True), "note": field(c, "note", 240, True),
             "section": field(c, "section", 64, True), "art": field(c, "art", 64, True)}
        if "headline" in c:
            p["headline"] = field(c, "headline", 16)
            require(len(p["headline"].splitlines()) == 1, "headline 请写成单行")
        if "shareText" in c:
            p["shareText"] = field(c, "shareText", 72)
        if "shareDefault" in c:
            require(type(c["shareDefault"]) is bool, "shareDefault 需要布尔值")
            p["shareDefault"] = c["shareDefault"]
        if "shareCounts" in c:
            counts = c["shareCounts"]
            require(p.get("shareDefault") is True, "分享数据需要显式设置 shareDefault 为 true")
            require(isinstance(counts, dict) and counts and counts.keys() <= {"checkIn", "spacing", "multiToolDays"},
                    "shareCounts 只支持已定义的小票数据")
            for key, count in counts.items():
                require(type(count) is int and 0 < count <= (366 if key == "multiToolDays" else 9999999),
                        "shareCounts 需要有效的正整数")
            p["shareCounts"] = dict(counts)
        if "bars" in c:
            require(type(c["bars"]) is int and 2 <= c["bars"] <= 12, "bars 应为 2 至 12 的整数")
            p["bars"] = c["bars"]
        if "mood" in c:
            require(c["mood"] in ("drive", "quiet", "lift"), "mood 请用 drive、quiet 或 lift")
            p["mood"] = c["mood"]
        if "items" in c or p["art"] in ("shelf", "compare", "persona", "records", "stat", "agents"):
            items = c.get("items")
            require(isinstance(items, list) and 1 <= len(items) <= 60, "items 应有 1 至 60 项")
            require(p["art"] != "compare" or len(items) == 2, "对照图需要两项")
            require(p["art"] != "persona" or len(items) == 4, "人格卡需要四条轴的依据")
            require(p["art"] != "records" or 2 <= len(items) <= 8, "数据卡需要 2 至 8 项")
            require(p["art"] != "stat" or len(items) == 1, "单个数字页只放一项")
            require(p["art"] != "agents" or 2 <= len(items) <= 6, "助手对比需要 2 至 6 位助手")
            p["items"] = []
            for item in items:
                one = {"name": field(item, "name", 32), "detail": field(item, "detail", 140)}
                value = field(item, "value", 16, True)
                require(p["art"] not in ("records", "stat", "agents") or value, "数据卡每项都要有 value")
                if value:
                    one["value"] = value
                p["items"].append(one)
        if "persona" in c or p["art"] == "persona":
            card = c.get("persona")
            require(isinstance(card, dict) and p["art"] == "persona", f"第 {number} 章 persona 需配合 art=persona")
            code = field(card, "code", 4)
            require(re.fullmatch(r"[BJ-][TC-][FO-][DE-]", code), "人格代码应为四位，如 BCFD，未判定的轴写 -")
            p["persona"] = {"code": code, "name": field(card, "name", 16), "line": field(card, "line", 60)}
        if "quiz" in c or p["art"] == "quiz":
            quiz = c.get("quiz")
            require(isinstance(quiz, dict) and p["art"] == "quiz", f"第 {number} 章 quiz 需配合 art=quiz")
            options, answer = quiz["options"], quiz["answer"]
            require(isinstance(options, list) and 2 <= len(options) <= 4 and
                    type(answer) is int and 0 <= answer < len(options), "小测需要 2 至 4 个选项和有效答案序号")
            choices = [field({"option": opt}, "option", 32) for opt in options]
            require(len(set(choices)) == len(choices), "选项重复")
            p["quiz"] = dict(options=choices, answer=answer, explain=field(quiz, "explain", 160))
        if p["art"] == "epithet":
            require("epithet" in result, "art=epithet 需要顶层 epithet")
            require(3 <= len(c.get("evidence") or []) <= 5, "称号页需要 3 至 5 条带日期的依据")
            require(p["note"], "称号页需要 note，写明依据边界，并说明这不是性格测试")
        if "part" in c:
            require(type(c["part"]) is int and c["part"] > 0, "part 应为正整数")
            p["part"] = c["part"]
        require(re.fullmatch(r"[\w.-]*", p["art"]), "art 请使用短标识符")
        require(isinstance(c["evidence"], list) and 1 <= len(c["evidence"]) <= 16, "每一章都要有带日期的依据")
        p["evidence"] = []
        for e in c["evidence"]:
            date = dt.date.fromisoformat(e["date"])
            require(date.year == year and str(date) == e["date"], "证据日期与报告年份不符")
            p["evidence"].append({"date": str(date), "fact": field(e, "fact", 220)})
        dates = {e["date"] for e in p["evidence"]}
        for key, check, art in (("growth", validate_growth, "growth"), ("promises", validate_promises, "promises")):
            if key in c or p["art"] == art:
                require(p["art"] == art and key in c, f"第 {number} 章 {key} 需配合 art={art}")
                p[key] = check(c[key], year, dates)
        result["chapters"].append(p)
    return result


# Built-in illustrations draw these fields at fixed widths and end longer text with "…".
ART = ("calendar", "mix", "ticket", "record", "compare", "shelf", "quiz", "persona", "records", "stat", "agents", "epithet",
       "growth", "promises", "voice")
FIT = {"section": 12, "name": 8, "detail": 32, "quote": 40, "growth": 19, "promise": 18}


def stat_pages(story):
    """Count data pages: the number may be the big text, or sit in the title beside a quoted phrase."""
    return sum(1 for c in story["chapters"]
               if c["art"] in ("stat", "records") and c.get("items")
               and re.search(r"\d", c["items"][0]["value"] + c["title"]))


def fit_warnings(story):
    """Name fields the built-in art will cut, so the draft is fixed before rendering."""
    notes = []
    for n, c in enumerate(story["chapters"], 1):
        rows = []
        # Without another built-in art, a chapter with a quote is drawn as "voice".
        if c.get("quote") and c["art"] not in ART[:-1]:
            rows.append(("quote", c["quote"], FIT["quote"]))
        if c["art"] == "shelf":
            rows.append(("section", c["section"], FIT["section"]))
            rows += [(f"items[{i}].name", v["name"], FIT["name"]) for i, v in enumerate(c["items"][:4])]
        if c["art"] == "compare":
            for i, v in enumerate(c["items"]):
                rows += [(f"items[{i}].name", v["name"], FIT["name"]),
                         (f"items[{i}].detail", v["detail"], FIT["detail"])]
        if c["art"] == "growth":
            for i, v in enumerate(c["growth"]):
                rows += [(f"growth[{i}].before", v["before"], FIT["growth"]),
                         (f"growth[{i}].after", v["after"], FIT["growth"])]
        if c["art"] == "promises":
            rows += [(f"promises[{i}].text", v["text"], FIT["promise"]) for i, v in enumerate(c["promises"])]
        notes += [f"第 {n} 章 {key} 有 {len(v)} 字，插图只显示前 {cap} 字"
                  for key, v, cap in rows if len(v) > cap]
    return notes


class OfflineTemplate(HTMLParser):
    """Reject common mistakes in reviewed templates. This is not a JS sandbox."""

    def __init__(self):
        super().__init__()
        self.head = None
        self.in_data = False
        self.has_data = False

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "head":
            require(self.head is None, "模板只能有一个 head")
            line, col = self.getpos()
            self.head = line, col + len(self.get_starttag_text())
        require(tag not in ("base", "iframe", "frame", "object", "embed"), "不支持外部嵌入")
        if tag == "meta":
            require((attr.get("http-equiv") or "").strip().lower() != "refresh", "禁止页面跳转")
        if tag == "script":
            require(self.head is not None and "src" not in attr, "脚本必须内联，且在 head 开始之后")
            self.in_data = attr.get("id") == "data" and attr.get("type") == "application/json"
        for name, value in attrs:
            if name in ("src", "href", "xlink:href", "action", "formaction", "poster",
                        "srcset", "imagesrcset", "ping", "background", "manifest"):
                value = (value or "").strip().lower()
                require(value.startswith("#") or
                        (tag in ("img", "image", "audio", "video", "source", "link")
                         and name not in ("srcset", "imagesrcset", "ping")
                         and value.startswith(("data:", "blob:"))), "模板不能引用外链或本地文件")

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_data = False

    def handle_data(self, data):
        if self.in_data and data.strip() == MARKER:
            self.has_data = True


def render_html(template, stats, story):
    template = template.replace("__ALBUM_DATA__", MARKER)  # Legacy templates.
    check = OfflineTemplate()
    check.feed(template)
    check.close()
    require(check.head is not None, "模板需要显式的 <head>")
    require(template.count(MARKER) == 1 and check.has_data,
            '模板需含唯一的 <script id="data" type="application/json">__YEARBOOK_DATA__</script>')
    require(not re.search(r"(?i)@import\b|\b(?:javascript|vbscript)\s*:|"
                          r"\b(?:fetch|sendBeacon|import|window\.open|location\.(?:assign|replace))\s*\(|"
                          r"\b(?:XMLHttpRequest|WebSocket|EventSource)\b|"
                          r"""\b(?:src|href|location(?:\.href)?)\s*=\s*['"`](?:https?:)?//""",
                          template), "请移除模板中的网络请求、跳转或外部脚本")
    for url in re.findall(r"(?i)\burl\(([^)]*)\)", template):
        require(url.strip().strip("'\"").lower().startswith(("#", "data:", "blob:")),
                "样式必须使用内联资源")
    line, col = check.head
    pos = sum(len(row) + 1 for row in template.split("\n", line - 1)[:-1]) + col
    # Inspect template branding before inserting personal text, which may quote old names.
    require(not re.search(r"""(?i)(?:class=["']report-name["'][^>]*>|<title[^>]*>|<h1[^>]*>|"""
                          r"""(?:posterTitle|document\.title)\s*=\s*['"])[^<'"\n]{0,80}Vibe Coding 年度总结""",
                          template), "模板仍使用旧标题，请更新为 AI 年度回忆录")
    manifest = Path(__file__).resolve().parents[1] / "SHA256SUMS"
    version = hashlib.sha256(manifest.read_bytes()).hexdigest()[:16] if manifest.is_file() else "unversioned"
    build = f'<meta name="yearbook-build" content="{version}">'
    template = template[:pos] + CSP + build + template[pos:]
    data = json.dumps([stats, story], ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    data = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    if "__ATLAS_RESULT_ID__" in template:
        # Scope the local completion flag to this public report, even on shared demo URLs.
        report_id = hashlib.sha256(data.encode("ascii")).hexdigest()[:24]
        template = template.replace("__ATLAS_RESULT_ID__", report_id)
    return template.replace(MARKER, data)


def select_template(story, theme=None, custom=None):
    if custom:
        require(custom.suffix.lower() == ".html" and custom.is_file(), "请提供已审查的本地 .html 模板")
        story["theme"] = story["theme"] or "custom"
        return custom
    choice = theme or story["theme"] or "atlas"
    require(choice in THEMES, "自定义主题需通过 --template 指定已审查的本地 HTML 模板")
    story["theme"] = choice
    # Both players share the offline template. "album" retains the record sleeve.
    return ASSETS / ("album.html" if choice == "show" else choice + ".html")


# Decide once, before bundling, so an offline report carries only its own props.
ATLAS_PROPS = frozenset(("calendar", "daily", "clock", "revise", "launch", "project", "thanks"))
ATLAS_BOARDS = {"agents": "clip", "assistant": "stats", "growth": "book",
                "promises": "note", "moments": "note"}
ATLAS_BACKDROPS = {"work": "sky", "launch": "sky", "phrase": "voice", "talk": "d2", "night": "d3", "epithet": "slate"}
ATLAS_SCENES = (
    ("连续", "calendar"),
    ("最长的项目|陪你最久|捡起来|又回来做", "project"),
    ("灵感|活跃时段|开口的时段|发消息最多的时段|对话时刻", "clock"),
    ("最晚|夜里|凌晨|深夜", "night"),
    ("最多的话|口头禅", "phrase"),
    ("最长的一场|最长对话|打招呼|开场白|说完这句话以后", "talk"),
    ("长对话|超过 50 轮", "threads"),
    ("谢谢|礼貌|道谢", "thanks"),
    ("第一句|第一个项目|第一件作品|首个项目", "launch"),
    ("最投入|最忙的一天|消息最多的一天", "daily"),
    ("同日切换|换着用|多助手", "switch"),
    ("死磕|反复修改", "revise"),
)


ATLAS_GUIDE = re.compile(r"翻页(?:之)?前|(?:年报)?(?:阅读|翻页|操作)(?:指南|说明|提示|引导)|如何(?:阅读|翻阅)这(?:本|份)年报")
ATLAS_INSTRUCTION = re.compile(
    r"^(?:请|先|不妨|试试|试着|你可以|现在|接着|再|来|把)*"
    r"(?:鼠标|光标|点(?!点)|按|滑|[向往][左右上下]滑|将鼠标|移动鼠标)"
    r".{0,20}(?:下页|下一页|上一页|翻页|翻几页|读年报|看年报|这份年报)")


def atlas_content(story):
    """Validate Atlas chapters and normalize headings without changing the source draft."""
    content = [c for c in story["chapters"] if not c.get("persona")]
    require(content, "请至少提供一段非人格章节的年报正文")
    for n, chapter in enumerate(content, 1):
        # A real product story may quote the user's feedback about a button.
        guide = ATLAS_GUIDE.fullmatch(chapter["section"])
        instruction = any(ATLAS_INSTRUCTION.match(re.sub(r"\s+", "", chapter.get(k, "")))
                          for k in ("title", "headline", "body"))
        require(not guide and not instruction,
                f"第 {n} 章是阅读引导。删除翻页教程，更新 cases 章号，直接从用户的作品或真实经历开始。")
        if chapter["art"] == "epithet":
            # Keep prose intact. Older drafts put the name in either heading.
            name = story["epithet"]["zh"]
            page = chapter.copy()
            if name in page["title"]:
                if page.get("headline") in (name, page["title"]):
                    page.pop("headline")
            elif page.get("headline") in (None, page["title"]):
                page["headline"] = name
            content[n - 1] = page
    return content


def atlas_copy_issues(chapters):
    """Limit new drafts at preflight. Keep old, approved text intact on re-render."""
    for n, page in enumerate(chapters, 1):
        body = len(page["body"])
        quote = len(page.get("quote", ""))
        if body > 70 or quote > 32 or body + quote > 85:
            yield (f"第 {n} 章正文 {body} 字、引语 {quote} 字，请将正文压到 70 字以内、"
                   "引语 32 字以内、合计不超过 85 字。保留一个动作和结果，细节移入 evidence。")


def atlas_warnings(chapters):
    for n, page in enumerate(chapters, 1):
        art = page["art"]
        if art and art not in ART:
            yield f"第 {n} 章 art 为自定义标识，将按内容选择场景，请核对插图"
        if len(page["title"]) > 23:
            yield f"第 {n} 章文字较长，请缩短 title 或 body，并检查手机排版"
        if art in ("growth", "promises", "epithet") and page.get("items"):
            yield f"第 {n} 章 {art} 不展示 items，请把必要信息移到该页专用字段或正文"
        if art == "epithet" and page.get("headline"):
            yield f"第 {n} 章称号页自动排版，旧稿 headline 请核对是否与称号或标题重复"
        elif page.get("headline") and n != 1 and art not in ("stat", "records"):
            yield f"第 {n} 章建议把 headline 合入 title，避免额外大字挤压正文"


def atlas_scene(chapter, index, first_work):
    if index == 0 and first_work:
        return "work"
    if chapter["art"] in ("growth", "promises", "epithet", "agents"):
        return chapter["art"]
    if chapter["art"] == "records" and chapter.get("items") and all(
            re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", item["name"]) for item in chapter["items"]):
        return "moments"
    first = (chapter.get("items") or [{}])[0]
    if chapter["art"] in ("stat", "records") and (
            chapter["section"] in KNOWN or "爱用" in chapter["section"] and first.get("name") in KNOWN):
        return "assistant"
    label = chapter["section"] + " " + (chapter.get("items") or [{}])[0].get("name", "")
    for pattern, scene in ATLAS_SCENES:
        if re.search(pattern, label):
            return scene
    if re.search("长对话|超过 50 轮", chapter["title"]):
        return "threads"
    if re.search("同日切换|换着用|多助手", chapter["title"]):
        return "switch"
    if chapter["art"] == "calendar":
        return "calendar"
    # An unmatched section should not imply a late night or a long conversation.
    return "first"


# Choose a costume from the public title. No personality score is needed.
TITLE_PORTRAITS = (
    ("导演|制片|剪辑|场记|摄影|director|filmmaker", "director"),
    ("指挥|调度|统筹|调音|conductor|orchestrator", "conductor"),
    ("建筑|架构|蓝图|architect", "architect"),
    ("侦探|破案|追踪|探案|detective", "detective"),
    ("研究|实验|科学|科研|scientist|researcher", "scientist"),
    ("工程|机械|修理|维修|engineer", "engineer"),
    ("黑客|程序|代码|开发|编程|coder|hacker|developer", "coder"),
    ("音乐|乐队|吉他|主唱|作曲|musician|singer|guitarist", "musician"),
    ("策展|画师|画家|设计|美术|艺术|curator|designer|artist", "curator"),
    ("创业|合伙人|创始|火箭|founder|entrepreneur", "founder"),
    ("产品|策划|企划|规划|planner|product", "planner"),
    ("打磨|雕琢|精修|润色|校对|抛光|polisher|refiner", "polisher"),
    ("匠|手艺|雕刻|工坊|artisan|craft", "artisan"),
    ("搭档|伙伴|同伴|陪练|partner|companion", "partner"),
    ("冒险|探险|探索|开拓|领航|向导|explorer|pioneer", "explorer"),
    ("多面手|全能|多线|斜杠|百变|multitasker|generalist", "multitasker"),
)


def atlas_portrait(epithet):
    for title in (epithet["zh"], epithet["en"]):
        for pattern, name in TITLE_PORTRAITS:
            if re.search(pattern, title, re.I):
                return "portraits/" + name
    return "finale"


def atlas_template(template, first_work, scenes, epithet=None):
    """Bundle the artwork once, keeping files and user-supplied paths out of story JSON."""
    root = ASSETS / "atlas"

    def uri(data, mime):
        return "data:image/" + mime + ";base64," + base64.b64encode(data).decode("ascii")

    for name in ("style.css", "cover.css", "cover.js", "pages.js", "share.js"):
        template = template.replace("__ATLAS_" + name + "__", (root / name).read_text(encoding="utf-8"))
    template = template.replace("__ATLAS_BRAND__", uri((root / "botlearn.png").read_bytes(), "png"))
    # The receipt also needs tool logos when no comparison chapter was selected.
    tools = (root / "tools.svg").read_text(encoding="utf-8")
    template = template.replace("__ATLAS_TOOLS__", tools)
    for scene, pair in (("talk", ("d2", "m2")), ("night", ("d3", "m3"))):
        if scene not in scenes:
            for name in pair:
                template = template.replace("url('__ART_" + name + "__')", "none")
    for name in ("1", "2", "3", "desk", "d2", "m2", "d3", "m3", "d4", "peek", "rig"):
        if "__ART_" + name + "__" not in template:
            continue
        suffix = "svg" if name == "rig" else "webp"
        data = (root / (name + "." + suffix)).read_bytes()
        template = template.replace("__ART_" + name + "__", uri(data, "svg+xml" if suffix == "svg" else suffix))
    if "promises" in scenes:
        scenes = scenes | {"thanks"}
    props = {key: uri((root / (key + ".webp")).read_bytes(), "webp")
             for key in sorted(ATLAS_PROPS.intersection(scenes))}
    for name in sorted({ATLAS_BOARDS[scene] for scene in scenes if scene in ATLAS_BOARDS}):
        props["board-" + name] = uri((root / ("board-" + name + ".webp")).read_bytes(), "webp")
    if epithet:
        portrait = root / (atlas_portrait(epithet) + ".webp")
        props["portrait"] = uri(portrait.read_bytes(), "webp")
    template = template.replace("__ATLAS_PROPS__", json.dumps(props, separators=(",", ":")))
    # A first project and a paper plane use the same sky. Embed each backdrop once.
    backdrops = {ATLAS_BACKDROPS[key] for key in scenes if key in ATLAS_BACKDROPS}
    backdrops -= {"d2", "d3"}  # Already inlined as CSS custom properties.
    plates = {name: uri((root / (name + ".webp")).read_bytes(), "webp") for name in sorted(backdrops)}
    template = template.replace("__ATLAS_PLATES__", json.dumps(plates, separators=(",", ":")))
    picture = ""
    if first_work is not None:
        require(first_work.is_file(), "请选择已审核的本地作品截图")
        raw = first_work.read_bytes()
        require(raw.startswith(b"\x89PNG\r\n\x1a\n") and raw.endswith(b"IEND\xaeB\x60\x82"), "请提供完整的 PNG 截图")
        picture = uri(raw, "png")
    return template.replace("__ATLAS_PICTURE__", picture)


def token_label(n):
    if n < 1000:
        return str(n)
    factor = 1000
    for unit in "KMBTP":
        hundredths = (n * 100 + factor // 2) // factor
        if hundredths < 100000:
            return f"{hundredths // 100}.{hundredths % 100:02d}{unit}"
        factor *= 1000
    raise ValueError("Token 数超出范围")


def token_share(verb, n, total):
    pct = 100 * n / total
    if pct < 0.1:
        return verb + "不到 0.1%"
    if pct > 99.9 and n < total:
        return verb + " 99.9% 以上"
    return f"{verb} {pct:.1f}".removesuffix(".0") + "%"


def token_ranking(tokens):
    """The podium, and a note on what stays out of it. Assistants stand in when no model can be called the first."""
    total = tokens["total"]
    kind, other, names, note = "模型", usage.OTHER, dict(tokens.get("models") or {}), ""
    if names.get(other, 0) >= max((n for name, n in names.items() if name != other), default=0):
        kind, other, names, note = "助手", "其他助手", dict(tokens["agents"]), "没认出主力模型，改按助手排名。"
    rest = names.pop(other, 0)
    ranked = sorted(names.items(), key=lambda item: (-item[1], item[0]))
    if not ranked:
        return f"用量都来自{other}。", ""
    if rest * 100 >= total:
        note += f"另{token_share('有', rest, total)} 的用量认不出{kind}，没参加排名。"
    name, first = ranked[0]
    if first == total:
        return f"全年由 {name} 一个{kind}包场。", note
    if len(ranked) == 1:
        return f"{name} 一个{kind}就{token_share('拿下', first, total)}。", note
    podium = [f"{medal} {name} {token_share(verb, n, total)}" for medal, verb, (name, n) in
              zip(("冠军", "亚军", "季军"), ("拿下", "占", "占"), ranked)]
    return f"{len(ranked)} 个{kind}轮番上场，{'，'.join(podium)}。", note


def token_page(tokens):
    total = tokens["total"]
    ranking, unranked = token_ranking(tokens)
    ranking = ranking.replace("-", "-\u2060")  # Chrome can end a line inside GPT-5.4, or inside a date.
    day = dt.date.fromisoformat(tokens["peakDay"])
    date = f"{day.month}\u00a0月\u00a0{day.day}\u00a0日"
    if tokens["peak"] == total:
        title, body = f"只有 {date}这一天\n留下了用量记录。", ranking
    else:
        title = "你一年竟然用了\n这么多 Token！" if total >= 10**6 else "这一年的 Token，\n你用得真省！"
        body = ranking + f"{date}最上头，一天就烧掉 {token_label(tokens['peak'])} Token。"
    imported = tokens.get("source") == "tokscale"
    # Say what the total covers before the share that has a price. The two are easy to confuse.
    note = "用量和日期取自 Tokscale，部分数字是估算值" if imported else "这里只算有记录的用量，也算上了缓存"
    delegated = [name for name, key in (("子代理", "subagentTokens"), ("自动任务", "automaticTokens")) if tokens.get(key)]
    if delegated:
        share = 100 * (tokens.get("subagentTokens", 0) + tokens.get("automaticTokens", 0)) / total
        note += f"，{'和'.join(delegated)}占 {share:.0f}%" if share >= 1 else f"，{'和'.join(delegated)}占不到 1%"
    note += "。" + unranked
    if tokens.get("dailySummaryTokens"):
        note += f"{token_label(tokens['dailySummaryTokens'])} 来自 Claude Code 的每日汇总，对应的日志没有留下。"
    if tokens.get("unreadLogs"):
        note += f"还有 {tokens['unreadLogs']} 处日志没能读完整。"
    price = ""
    covered = tokens.get("pricedTokens", 0)
    if tokens.get("usdNano") and covered * 2 >= total:
        def money(value, symbol):
            if value < Decimal("0.01"):
                return f"不足 {symbol}0.01"
            rounded = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return f"{symbol}{rounded:,.2f}"

        usd = Decimal(tokens["usdNano"]) / 10**9
        yuan = money(usd * Decimal(CNY_PER_USD), "¥")
        dollars = money(usd, "$")
        prefix = "部分用量" if covered * 10 < total * 9 else ""
        price = f"{prefix}价值约 {yuan} / {dollars}"
        if yuan.startswith("不足"):
            price = f"{prefix}价值{yuan} / {dollars}"
        scope = "全部用量" if covered == total else f"其中 {covered * 1000 // total / 10:.1f}% 的用量"
        if imported:
            note += f"Tokscale 估算了{scope}的价值，不代表实际支出。"
        elif tokens.get("includesLoggedCost"):
            note += f"金额算入了{scope}，含工具记录金额，不代表实际支出。"
        else:
            note += f"按 API 单价折算了{scope}，不代表实际支出。"
    if tokens.get("workbuddySummary"):
        note += "旧版 WorkBuddy 的用量记在最后更新那天。"
    return dict(scene="assistant", art="stat", tokenChart=True, section="年度 Token 榜",
                title=title, items=[dict(name="Token", value=token_label(total))],
                **(dict(tokenValue=price, fx=f"{FX_DAY} · $1 = ¥{CNY_PER_USD}") if price else {}),
                body=body + ("\n" + price if price else ""),
                tokenNote=note, shareDefault=False)


def assemble(path, stats, story, music=None, first_work=None, *, require_work=False):
    template = path.read_text(encoding="utf-8-sig")
    if path == ASSETS / "atlas.html":
        content = atlas_content(story)
        require(first_work or not require_work,
                "请先用 scripts/find_work.py 在获准的项目目录查找首件作品，核实截图后加 --first-work WORK/first.png。"
                "确实无图才用 --no-first-work unavailable、private 或 nonvisual。")
        chapters = [dict(c, scene=atlas_scene(c, i, first_work)) for i, c in enumerate(content)]
        if stats.get("tokens"):
            # Some older drafts put an outlook after the award. Keep the closing pair together.
            award = next((c for c in chapters if c["scene"] == "epithet"), None)
            if award is not None:
                chapters.remove(award)
            chapters.append(token_page(stats["tokens"]))
            stats = dict(stats, tokenLabels={n: token_label(n) for n in
                                            [stats["tokens"]["total"], *stats["tokens"]["monthly"]]})
            if award is not None:
                chapters.append(award)
        for chapter in chapters:
            if chapter["scene"] in ATLAS_BOARDS:
                chapter["board"] = ATLAS_BOARDS[chapter["scene"]]
            if chapter["scene"] in ATLAS_BACKDROPS:
                chapter["backdrop"] = ATLAS_BACKDROPS[chapter["scene"]]
        story = dict(story, chapters=chapters)
        template = atlas_template(template, first_work, {c["scene"] for c in chapters}, story.get("epithet"))
    else:
        require(first_work is None, "--first-work 仅适用于 atlas 主题")
    if music is not None:
        require("__YEARBOOK_SCORE__" in template, "--music 仅适用于支持配乐的放映模板")
        story = dict(story, music=mp3_payload(music))
    # Older copies of the show template contain the player placeholder alone.
    if "__YEARBOOK_PLAYER__" in template and "__YEARBOOK_COURSE_QR__" not in template:
        template = template.replace("__YEARBOOK_PLAYER__", "__YEARBOOK_COURSE_QR__\n__YEARBOOK_PLAYER__")
    for marker, name in (("__YEARBOOK_SCORE__", "score.js"),
                         ("__YEARBOOK_PLAYER__", "player.js"),
                         ("__YEARBOOK_COURSE_QR__", "course-qr.js")):
        if marker in template:
            template = template.replace(marker, (ASSETS / name).read_text(encoding="utf-8"))
    return render_html(template, stats, story)


def main():
    ap = argparse.ArgumentParser(description="用核实过的成稿和汇总数据生成一份离线网页")
    for name in ("stats", "story"):
        ap.add_argument("--"+name, type=Path, required=True)
    ap.add_argument("--out", type=Path, help="输出 .html；只用 --check 时可省略")
    ap.add_argument("--theme", choices=THEMES, help="内置主题，默认使用 story.theme 或 atlas")
    ap.add_argument("--template", type=Path, help="已人工审查的本机单文件 HTML，优先于 --theme")
    ap.add_argument("--music", type=Path, help="可选，嵌入有使用权的本地 MP3，保留按日生成的配乐以供切换")
    work = ap.add_mutually_exclusive_group()
    work.add_argument("--first-work", type=Path, help="atlas 首章展示的已脱敏 PNG 原图，会完整嵌入报告")
    work.add_argument("--no-first-work", choices=("unavailable", "private", "nonvisual"),
                      help="无可核实的原图、不可公开或无可视产物时，明确使用插画")
    ap.add_argument("--review", type=Path, help="同时复核成稿内的私有 cases，写入新 .md 文件")
    ap.add_argument("--check", action="store_true", help="只校验成稿并提示插图会截断的字段，不写文件")
    ap.add_argument("--force", action="store_true", help="覆盖本次任务自己生成的同名成品和复核文件")
    a = ap.parse_args()
    try:
        require(a.check or a.out is not None, "请用 --out 指定输出文件")
        require(a.out is None or a.out.suffix.lower() == ".html", "输出文件需要 .html 扩展名")
        stats = validate_stats(json.loads(a.stats.read_text(encoding="utf-8-sig")))
        draft = json.loads(a.story.read_text(encoding="utf-8-sig"))
        story = validate_story(draft, stats["year"])
        if a.review:
            from audit import audit
            require(a.review.suffix.lower() == ".md", "复核文件需用 .md 扩展名")
            require("cases" in draft, "合并复核时在私有成稿顶层写入 cases")
            matrix = json.loads(a.stats.with_name("projects.json").read_text(encoding="utf-8"))
            require(matrix["year"] == stats["year"] and
                    sum(m["messages"] for m in matrix["monthly"].values()) == stats["messages"],
                    "请使用与 stats.json 相同批次的 projects.json")
            review = audit(matrix, story, draft)
        path = select_template(story, a.theme, a.template)
        atlas = path == ASSETS / "atlas.html"
        require(atlas or not a.no_first_work, "--no-first-work 仅适用于 atlas 主题")
        require_work = "cases" in draft and not story["demo"] and not a.no_first_work
        html = assemble(path, stats, story, a.music, a.first_work, require_work=require_work)
        if atlas:
            story = dict(story, chapters=[c for c in story["chapters"] if not c.get("persona")])
            issues = list(atlas_copy_issues(story["chapters"]))
            if a.check and issues:
                raise ValueError("\n".join(issues))
            for warning in issues + list(atlas_warnings(story["chapters"])):
                print("提示：" + warning, file=sys.stderr)
            if a.first_work:
                print("Atlas 首章将展示作品截图。请核对截图、标题、引语属于同一项目。", file=sys.stderr)
            elif not story["demo"]:
                print("Atlas 首章使用插画，未嵌入真实截图。交付时说明原因。", file=sys.stderr)
        notes = fit_warnings(story) if path == ASSETS / "album.html" else []
        if atlas and not story["demo"] and stat_pages(story) < 5:
            print("提示：" "带数字的年度之最只有 %d 页，少于 5 页。按 references/persona.md 的页面顺序补齐："
                         "陪你最久的项目、连续使用 AI 最久的一次、最长的一场对话、最晚的一条消息、"
                         "你说得最多的话、年度爱用 Agent。" % stat_pages(story), file=sys.stderr)
        for note in notes:
            print("提示：" + note, file=sys.stderr)
        if a.check:
            if a.review:
                print(review.split("## 编辑复核")[-1].strip())
            print(f'校验通过，{len(story["chapters"])} 章，{len(notes)} 处插图会截断。未写入文件。')
            return
        mode = "w" if a.force else "x"
        for target in (a.out, a.review):
            require(target is None or not target.is_symlink(), "输出路径不能是符号链接")
        if a.review:
            require(a.force or not a.out.exists(), "请更换输出文件名，或加 --force 覆盖本次生成的文件")
            a.review.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with open(a.review, mode, encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as f:
                f.write(review+"\n")
            print(review.split("## 编辑复核")[-1].strip())
        a.out.parent.mkdir(parents=True, exist_ok=True)
        with a.out.open(mode, encoding="utf-8", newline="\n") as f:
            f.write(html)
        print(f'{len(story["chapters"])} 章，{stats["activeDays"]} 个活跃日。{a.out}')
    except FileExistsError:
        ap.error("文件已存在。换个文件名，或确认是本次生成的文件后加 --force 覆盖")
    except (ValueError, TypeError, KeyError, OSError, AttributeError, OverflowError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")  # Few Windows code pages can encode Chinese.
    main()
