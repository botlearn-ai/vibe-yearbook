"""Build an offline skill, Atlas preview and immutable download files. No cloud access."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://dl.botlearn.com.cn/yearbook/"
ZIP = "vibe-yearbook.zip"
# Never glob a developer's worktree for release contents.
GUIDES = tuple(f"references/{name}.md" for name in
               ("editorial", "outcomes", "persona", "show", "sources", "speed"))
SAMPLES = (
    "examples/messages.jsonl", "examples/plan.json", "examples/story.json",
    "examples/show.json", "examples/show-stats.json", "examples/persona-stats.json",
    "examples/persona-story.json", "examples/persona/cc.jsonl", "examples/persona/codex.jsonl",
)


def read_input(root, name):
    path = root / name
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Missing or linked release input: {name}")
    return path.read_bytes()


def inputs(root, revision):
    files = {name: read_input(root, name) for name in
             ("SHA256SUMS", "agents/openai.yaml", *GUIDES, *SAMPLES)}
    for line in files["SHA256SUMS"].decode().splitlines():
        match = re.fullmatch(
            r"([a-f0-9]{64})  ((?:assets/(?:atlas/)?[\w-]+\.(?:html|css|svg|js|webp)"
            r"|assets/atlas/botlearn\.png"
            r"|assets/atlas/portraits/[\w-]+\.webp"
            r"|scripts/[\w-]+\.(?:py|cjs)))", line)
        if not match:
            raise ValueError(f"Unexpected SHA256SUMS entry: {line}")
        digest, name = match.groups()
        data = read_input(root, name)
        if name in files or sha256(data).hexdigest() != digest:
            raise ValueError(f"Duplicate or mismatched release input: {name}")
        files[name] = data
    skill = read_input(root, "SKILL.md").decode()
    if BASE + ZIP not in skill or "## 从 URL 开始\n" not in skill:
        raise ValueError("Missing download link or instructions")
    version = sha256(files["SHA256SUMS"]).hexdigest()[:16]
    skill = skill.replace("## 从 URL 开始\n", f"## 从 URL 开始\n\n工具包版本 `{version}`。\n", 1)
    files["SKILL.md"] = skill.replace(BASE, f"{BASE}releases/{revision}/").encode()
    return files


def build(root, revision, out):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Expected a full lowercase Git commit ID")
    if out.is_symlink() or (out.exists() and any(out.iterdir())):
        raise ValueError("Output must be a new or empty directory")
    files = inputs(root.resolve(), revision)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / ZIP
        # ZipInfo fixes timestamp and uses ZIP_STORED, independent of OS and zlib.
        with ZipFile(archive, "x") as z:
            for name, data in sorted(files.items()):
                info = ZipInfo(f"vibe-yearbook/{name}")
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                z.writestr(info, data)
        # Use exactly what a recipient unpacks, never a local module or private draft.
        with ZipFile(archive) as z:
            z.extractall(tmp)
        subprocess.run([
            sys.executable, "-B", "-E", "-s", "scripts/render.py", "--theme", "atlas",
            "--stats", "examples/persona-stats.json", "--story", "examples/persona-story.json",
            "--out", "../demo.html",
        ], cwd=Path(tmp) / "vibe-yearbook", check=True)
        public = {name: files[name] for name in (*GUIDES, "assets/course-qr.js")}
        public[ZIP] = archive.read_bytes()
        public["demo.html"] = (Path(tmp) / "demo.html").read_bytes()

    # The ZIP cannot contain its own hash. Embed it only in the public entry point.
    digest = sha256(public[ZIP]).hexdigest()
    heading = "## 从 URL 开始\n"
    check = f"\n下载后先核对 ZIP 的 SHA-256，预期值为 `{digest}`。校验失败就停止使用这份文件。\n"
    public["SKILL.md"] = files["SKILL.md"].decode().replace(heading, heading + check, 1).encode()
    guide = public["references/show.md"].decode()
    public["references/show.md"] = re.sub(
        r"\[([^\]]+)\]\(\.\./(examples/show(?:-stats)?\.json)\)", r"\1（包内 `\2`）", guide).encode()
    public["SHA256SUMS"] = "".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(public.items())
    ).encode()
    for name, data in public.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(ROOT, args.revision, args.out)
