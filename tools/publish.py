"""Publish a verified release from main. No credentials or release tooling in the ZIP."""
import argparse
import concurrent.futures
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import urllib.request

BASE = "https://dl.botlearn.com.cn/yearbook/"
TYPES = {".md": "text/markdown; charset=utf-8", ".html": "text/html; charset=utf-8",
         ".zip": "application/zip", ".js": "text/javascript; charset=utf-8",
         "": "text/plain; charset=utf-8"}
CORE = {"SKILL.md", "demo.html", "vibe-yearbook.zip", "assets/course-qr.js"}
INDEX = "SHA256SUMS"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def manifest(data):
    files = {}
    for line in data.decode("ascii").splitlines():
        checksum, sep, name = line.partition("  ")
        if (not sep or not re.fullmatch("[a-f0-9]{64}", checksum) or name in files or
                not (name in CORE or re.fullmatch(r"references/[a-z0-9_-]+\.md", name))):
            raise ValueError(f"Invalid release manifest row: {line!r}")
        files[name] = checksum
    if not CORE <= files.keys():
        raise ValueError("Incomplete release")
    return files


def fetch(key, expected=None, attempts=3):
    url = BASE + key
    for n in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=25) as res:
                mime = TYPES[Path(key).suffix].split(";")[0]
                if res.status != 200 or res.url != url or res.headers.get_content_type() != mime:
                    raise ValueError(f"Unexpected CDN response: {key}")
                data = res.read()
                if expected and digest(data) != expected:
                    raise ValueError(f"CDN checksum mismatch: {key}")
                return data
        except (OSError, ValueError):
            if n == attempts - 1:
                raise
            time.sleep(min(2 ** n, 12))


def upload(path, key, immutable):
    headers = ("public,max-age=31536000,immutable" if immutable
               else "public,max-age=60,must-revalidate")
    cmd = ["aws", "s3api", "put-object", "--bucket", os.environ["YEARBOOK_BUCKET"],
           "--key", "yearbook/" + key, "--body", str(path), "--cache-control", headers,
           "--content-type", TYPES[path.suffix], "--no-cli-pager"]
    if immutable:
        cmd += ["--if-none-match", "*"]
    proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if proc.returncode:
        # A rerun may find a previously uploaded key. The CDN read below still
        # has to match byte for byte before the release can be promoted.
        if not (immutable and "PreconditionFailed" in proc.stderr):
            raise RuntimeError(f"Upload failed: {key}: {proc.stderr}")


def active_revision():
    """Read the origin, not a potentially stale cached copy of the entry."""
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "active.md"
        proc = subprocess.run(
            ["aws", "s3api", "get-object", "--bucket", os.environ["YEARBOOK_BUCKET"],
             "--key", "yearbook/SKILL.md", "--no-cli-pager", str(dest)],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if proc.returncode:
            # S3 can return 403 for a missing key to a principal without ListBucket.
            if "NoSuchKey" in proc.stderr or "AccessDenied" in proc.stderr:
                print("::warning::No readable previous entry. Automatic restoration unavailable.")
                return None
            raise RuntimeError(proc.stderr)
        match = re.search(re.escape(BASE) + r"releases/([a-f0-9]{40})/vibe-yearbook\.zip",
                          dest.read_text(encoding="utf-8"))
        if not match:
            raise ValueError("Unrecognized existing entry, refusing to replace it")
        return match[1]


def publish(revision, directory, rollback=False, *, recover=True):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Expected a full commit SHA")
    prefix = f"releases/{revision}/"
    index = directory / INDEX
    if rollback:
        index.write_bytes(fetch(prefix + INDEX))
    checks = manifest(index.read_bytes())

    def verify(name):
        path = directory / name
        if not rollback:
            if path.is_symlink() or digest(path.read_bytes()) != checks[name]:
                raise ValueError(f"Invalid local file: {name}")
            upload(path, prefix + name, True)
        content = fetch(prefix + name, checks[name])
        if rollback:
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(content)

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(verify, checks))
    skill = (directory / "SKILL.md").read_text(encoding="utf-8")
    if (BASE + prefix + "vibe-yearbook.zip" not in skill or
            checks["vibe-yearbook.zip"] not in skill or
            BASE in skill.replace(BASE + prefix, "")):
        raise ValueError("Entry must pin the checked package and its own release URLs")
    if not rollback:
        upload(index, prefix + INDEX, True)
        fetch(prefix + INDEX, digest(index.read_bytes()))

    old = active_revision() if recover else None
    try:
        activate(directory, revision, checks)
    except Exception:
        if old and old != revision:
            print(f"::error::Promotion failed. Restoring {old}", flush=True)
            with tempfile.TemporaryDirectory() as tmp:
                publish(old, Path(tmp), rollback=True, recover=False)
        raise


def activate(directory, revision, checks):
    index = directory / INDEX
    # Stable convenience downloads are independent of the entry. The old
    # SKILL.md points to an immutable bundle throughout this step.
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda name: upload(directory / name, name, False),
                      sorted(checks.keys() - {"SKILL.md"})))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(fetch, name, checks[name], 11)
                   for name in ("vibe-yearbook.zip", "demo.html")]
        for future in futures:
            future.result()
    upload(index, INDEX, False)
    upload(directory / "SKILL.md", "SKILL.md", False)
    print("Published", revision, flush=True)
    fetch("SKILL.md", checks["SKILL.md"], attempts=11)
    print("Verified", BASE + "SKILL.md", checks["SKILL.md"], flush=True)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--revision", required=True)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--from-dir", type=Path)
    source.add_argument("--rollback", action="store_true")
    args = cli.parse_args()
    if not os.environ.get("YEARBOOK_BUCKET"):
        cli.error("Missing YEARBOOK_BUCKET")
    if args.rollback:
        with tempfile.TemporaryDirectory() as tmp:
            publish(args.revision, Path(tmp), rollback=True)
    else:
        publish(args.revision, args.from_dir)


if __name__ == "__main__":
    main()
