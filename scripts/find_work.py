#!/usr/bin/env python3
"""Find first-project previews by filename only in explicitly selected local folders."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

SKIP = {"node_modules", "vendor", "__pycache__", "venv", "coverage", "target"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp"}
PAGE = {".html", ".htm"}
PREVIEW = re.compile(r"截图|界面|预览|效果图|成品|screenshot|preview|screen[-_ ]?shot|^(first|work|cover|demo)$", re.I)


def candidates(roots, hints):
    """Rank likely artifacts. Do not read, execute, copy or approve any candidate."""
    hints = [s.strip().casefold() for s in hints if s.strip()]
    matches = {}
    for root in roots:
        if root.is_symlink() or not root.is_dir():
            raise ValueError("请指定获准查看的本地项目或作品目录")
        for folder, dirs, files in os.walk(root, followlinks=False):
            base = Path(folder)
            depth = len(base.relative_to(root).parts)
            dirs[:] = sorted(d for d in dirs if depth < 6 and not d.startswith(".") and d not in SKIP)
            for name in files:
                path = base / name
                ext = path.suffix.lower()
                if name.startswith(".") or ext not in IMAGE | PAGE:
                    continue
                stem = path.stem.casefold()
                exact = any(h in stem for h in hints)
                preview = bool(PREVIEW.search(stem))
                if not (exact or preview or ext in PAGE and stem == "index" or depth == 0 and ext in IMAGE):
                    continue
                if path.is_symlink() or not path.is_file():
                    continue
                matches[path] = (not exact, ext not in IMAGE, not preview, depth, str(path))
    return sorted(matches, key=matches.get)


def main():
    parser = argparse.ArgumentParser(description="只列出本地作品候选，须看图核对后才能传给 --first-work")
    parser.add_argument("roots", type=Path, nargs="+", help="已确认的项目、截图或导出目录")
    parser.add_argument("--hint", action="append", default=[], help="项目名或文件名关键词，可重复")
    args = parser.parse_args()
    try:
        found = candidates(args.roots, args.hint)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps({"count": len(found), "candidates": [str(p) for p in found[:20]]}, ensure_ascii=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")  # Few Windows code pages can encode Chinese.
    main()
