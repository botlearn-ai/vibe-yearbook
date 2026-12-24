#!/usr/bin/env python3
"""Cross-check a draft against the private project matrix. No raw text in output."""
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
import sys

from analyze import write_local


def require(valid, message):
    if not valid:
        raise ValueError(message)


def audit(matrix, draft, plan):
    year = matrix["year"]
    require(type(year) is int, "年份无效")
    projects = {p["id"]: p for p in matrix["projects"]}
    require(all(re.fullmatch(r"P[0-9]+", p) for p in projects), "项目编号无效")
    chapters = draft["chapters"]
    require(isinstance(chapters, list) and chapters, "故事为空")
    dates = []
    for c in chapters:
        days = [date.fromisoformat(ev["date"]) for ev in c["evidence"]]
        require(days and all(d.year == year for d in days), "依据缺失或跨年，请核实")
        dates.append(set(days))
    counts = Counter(d.strftime("%m") for ds in dates for d in ds)
    reasons, covered, used = set(), set(), set()
    flags = []
    for n, case in enumerate(plan["cases"], 1):
        for k in ("goal", "outcome", "why", "limit"):
            require(isinstance(case.get(k), str) and case[k].strip(),
                    f"第 {n} 项缺少 {k}，没找到下文就注明缺口")
        scope = case["projects"]
        require(isinstance(scope, list) and all(p in projects for p in scope),
                f"第 {n} 项项目编号与当前分析不符")
        indexes = case["chapters"]
        require(isinstance(indexes, list) and
                all(type(i) is int and 1 <= i <= len(chapters) for i in indexes),
                f"第 {n} 项章节序号不在成稿内")
        if indexes:
            dates_for_case = set().union(*(dates[i-1] for i in indexes))
            if len(dates_for_case) == 1:
                flags.append(f"第 {n} 项仅一天依据。核对是否只是例子、一次里程碑或本人明确纪念的事。")
            if scope and any(p != "P00" for p in scope):
                months = {d.strftime("%m") for d in dates_for_case}
                if not any(months.intersection(projects[p]["monthly"]) for p in scope):
                    flags.append(f"第 {n} 项的依据月份和所选项目无重叠。核对归属及外部成果日期。")
            used.update(indexes)
            covered.update(scope)
        else:
            reasons.update(scope)
    require(used == set(range(1, len(chapters)+1)), "存在未说明选材理由的章节")
    output = [f"# {year} 选材复核 · 仅本机", "",
              "项目编号仅适用于本次分析。日期按每段的不同依据日统计。"
              "记录量不能代替价值，留白只提示回查。", "",
              "| 月 | 输入 | 该月最多的已识别项目 | 未归类 | 依据日计数 |",
              "| --- | ---: | --- | ---: | ---: |"]
    missing = set()
    for i in range(1, 13):
        m = f"{i:02}"
        row = matrix["monthly"][m]
        require(set(row["topProjects"]) <= set(projects), "无效的月份或项目")
        total, unknown = row["messages"], row["unassigned"]
        require(all(type(n) is int and n >= 0 for n in (total, unknown)), "无效的输入数")
        output.append(f"| {m} | {total} | {', '.join(row['topProjects']) or '—'} | {unknown} | {counts[m]} |")
        missing.update(row["topProjects"])
        if total and not counts[m]:
            flags.append(f"{m} 月有记录、没有对应的依据日。先查后续再决定是否省略。")
    sustained = [p for p in projects if p != "P00"]
    if sustained:
        longest = max(projects[p]["activeDays"] for p in sustained)
        missing.update(p for p in sustained if projects[p]["activeDays"] == longest)
    for p in sorted(missing - covered - reasons):
        flags.append(f"{p} 是月度消息最多或全年活跃日最多的项目之一。请补查或记录省略原因。")
    if "P00" in projects:
        flags.append("有未归类输入。按目标和产物抽查这些记录，避免遗漏跨设备或临时目录的作品。")
    output += ["", "## 编辑复核", ""]
    output += ["- " + f for f in flags] or ["未发现上述结构缺口。"]
    output += ["", "仍需人工核对原话、结果归属、反例和标题。此检查无法确认事实、动机或真实影响。"]
    return "\n".join(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("analysis", "story", "plan", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    a = parser.parse_args()
    try:
        files = [a.analysis / "projects.json", a.story, a.plan]
        if a.out.exists() or a.out.is_symlink() or a.out.suffix.lower() != ".md":
            parser.error("请选择新的私有 .md 输出文件")
        report = audit(*(json.loads(f.read_text(encoding="utf-8-sig")) for f in files))
        a.out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_local(a.out, report)
    except (KeyError, TypeError, AttributeError, OSError, UnicodeError, json.JSONDecodeError):
        parser.error("输入缺失、格式不符或无法写入，见 references/editorial.md")
    except ValueError as exc:
        parser.error(str(exc))
    print("已生成私有选材复核，请阅读其中的遗漏提示。")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")  # Few Windows code pages can encode Chinese.
    main()
