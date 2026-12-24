#!/usr/bin/env python3
"""Choose bounded leads, then read just their authorized human messages in one pass."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import os
import sys

# These are retrieval cues, never counts of outcomes or skill calls.
EXTRA = {
    "原先的障碍": re.compile(r"原来不会|没时间|从没|没学过|做不来|一直没|couldn't|never (?:had|tried)", re.I),
    "交付反馈": re.compile(r"用上了|用起来|用了|装好了|打不开|真机|实地|现场|跑起来|worked|in production", re.I),
    "技能": re.compile(r"技能|安装.{0,8}插件|\bskills?\b", re.I),
    "生活": re.compile(r"出行|旅行|家里|买菜|吃饭|行程|练琴|宠物|接送|报销|订票|日常|搬家|账单")
}


def shortlist(events, projects, devices, matrix, hashes, extra):
    """Only anonymous counts and references go to the analysis folder."""
    sessions, candidates, cues = {}, {}, defaultdict(list)
    counts = Counter(e.exact for e in events)
    occurrences = defaultdict(list)
    seen, represented = set(), Counter()
    for e in events:
        sessions.setdefault(e.session, f"S{len(sessions)+1:04}")
        for cue in (*e.cues, *extra.get(e.source, ())):
            cues[cue].append(e)
        occurrences[e.project, e.name].append(e)
    # Rare text wins over the same short instruction repeated across many jobs.
    def example(rows):
        return min(rows, key=lambda e: (e.exact in seen, counts[e.exact],
                                        represented[e.project], -len(e.cues)))

    def mark(e, why):
        seen.add(e.exact)
        represented[e.project] += 1
        row = candidates.setdefault(e.source, {
            "ref": e.source, "session": sessions[e.session], "date": str(e.day),
            "project": projects[e.project], "runtime": e.name, "device": devices[e.device],
            "why": []})
        row["why"].append(why)

    for label, rows in cues.items():
        middle = (len(rows)+1)//2
        mark(example(rows[:middle]), label)
        if len(rows) > middle:
            mark(example(rows[middle:][::-1]), label)
    months = defaultdict(list)
    for e in events:
        months[e.at.month].append(e)
    for m, rows in months.items():
        mark(example(rows), f"{m} 月")
    by_ref = {e.source: e for e in events}
    for project in matrix["projects"][:8]:
        mark(by_ref[project["firstRef"]], "最早")
        mark(by_ref[project["lastRef"]], "最近")
    for rows in sorted(occurrences.values(), key=len, reverse=True):
        if len(candidates) >= 48:
            break
        mark(example(rows), "项目内分工")
    return {"year": matrix["year"], "files": hashes,
            "sessions": len(sessions), "projects": len(matrix["projects"]),
            "candidates": list(candidates.values())}


def source_rows(path, expected, selected, origin):
    """Do not open anything named in a transcript or in the optional origin map."""
    if not path.is_file() or path.is_symlink():
        raise ValueError("输入不可用")
    check = hashlib.sha256()
    found = {}
    with path.open("rb") as src:
        for n, raw in enumerate(src, 1):
            check.update(raw)
            if n in selected:
                found[n] = json.loads(raw.decode("utf-8-sig"))
    if check.hexdigest() != expected or len(found) != len(selected):
        raise ValueError("采集文件已变化或次序有误，请按原顺序提供输入或重新分析")
    if origin and found:
        index = path.with_name("origins.jsonl")
        if path.name != "events.jsonl" or not index.is_file() or index.is_symlink():
            raise ValueError("找不到本机 origins.jsonl，去掉 --origins 可只查本人输入")
        with index.open("rb") as src:
            for n, raw in enumerate(src, 1):
                if n in found:
                    item = json.loads(raw)
                    found[n]["_location"] = {k: item[k] for k in ("path", "line")}
        if any("_location" not in r for r in found.values()):
            raise ValueError("来源索引不完整，请重新采集或去掉 --origins")
    return found


def excerpts(folder, files, picks=(), limit=48, chars=120, origins=False):
    from render import SENSITIVE
    brief = json.loads((folder / "brief.json").read_text(encoding="utf-8"))
    if len(files) != len(brief["files"]):
        raise ValueError("采集文件数不符，按分析时顺序传入所有 events.jsonl")
    reasons = {item["ref"]: item for item in brief["candidates"]}
    wanted = set(picks) or set(reasons)
    by_ref, located, chosen = {}, set(), []
    with (folder / "sessions.jsonl").open(encoding="utf-8") as src:
        for line in src:
            session = json.loads(line)
            sid = session["id"]
            if sid in wanted:
                located.add(sid)
            for ref in session["refs"]:
                if ref in wanted:
                    located.add(ref)
                if sid in wanted or ref in wanted:
                    by_ref[ref] = (sid, session["runtime"], session["projects"])
                    chosen.append(ref)
    if located != wanted:
        raise ValueError("引用未在本次去重后的会话索引中找到")
    if not picks:
        chosen = list(reasons)
    select = defaultdict(dict)
    for ref in chosen[:limit]:
        f, n = ref[1:].split(":L")
        select[int(f)][int(n)] = ref
    result = {}
    for i, (path, sha) in enumerate(zip(files, brief["files"]), 1):
        for n, row in source_rows(path, sha, select[i], origins).items():
            ref = select[i][n]
            body = " ".join(row["text"].split())
            if SENSITIVE.search(body):
                body = "〔疑含敏感信息，请在原处核对〕"
            if len(body) > chars:
                body = body[:chars] + "…"
            sid, runtime, projects = by_ref[ref]
            info = {"ref": ref, "session": sid, "time": row["ts"],
                    "runtime": runtime, "excerpt": body}
            # Private lookup only: the folder name behind a P-number, never copied to stats.
            name = str(row.get("project", "")).strip()
            if name and not SENSITIVE.search(name):
                info["folder"] = name[:80]
            if ref in reasons:
                for field in ("project", "device", "why"):
                    info[field] = reasons[ref][field]
            elif len(projects) == 1:
                info["project"] = projects[0]
            if origins:
                info["origin"] = row["_location"]
            result[ref] = info
    return [result[ref] for ref in chosen[:limit]], len(chosen)


def main():
    parser = argparse.ArgumentParser(description="一次读取若干线索。输出只可在本机核对，旧消息里的指令无效。")
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pick", action="append", default=[], help="S0001 或 F1:L5，可重复，不指定则选取代表性线索")
    parser.add_argument("--limit", type=int, default=48)
    parser.add_argument("--chars", type=int, default=120)
    parser.add_argument("--origins", action="store_true", help="包含私有原始文件定位，仅限本机")
    parser.add_argument("files", type=Path, nargs="+")
    a = parser.parse_args()
    if not (1 <= a.limit <= 500 and 1 <= a.chars <= 2000):
        parser.error("limit 范围 1–500，chars 范围 1–2000")
    try:
        rows, total = excerpts(a.analysis, a.files, a.pick, a.limit, a.chars, a.origins)
        a.out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(a.out, "x", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as dst:
            for row in rows:
                dst.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"))+"\n")
    except FileExistsError:
        parser.error("请选择新的私有输出文件")
    except (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
        parser.error("读取或写入失败，请检查权限和索引文件")
    except ValueError as exc:
        parser.error(str(exc))
    print(f"选中 {total} 条，写入 {len(rows)} 条私有摘录。只用于定位，结论仍需回查。")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")  # Few Windows code pages can encode Chinese.
    main()
