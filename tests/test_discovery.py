"""Where assistants keep their logs on each system, and what must stay out. Synthetic homes only."""
import argparse
import collections
from contextlib import closing
from datetime import timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "scripts"), str(Path(__file__).resolve().parent)]
import clawdb
import collect
import logs
from test_logs import decoder, frame
import usage
import workbuddy

TS = "2025-03-01T03:00:00Z"
CONFIG = {"darwin": "Library/Application Support", "win32": "漫游 数据/Roaming", "linux": ".config"}


def link(path, target):
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        raise unittest.SkipTest("This account cannot create links")


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()/"用户 名"
        self.home.mkdir()

    def write(self, name, *rows):
        path = self.home/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        return path

    def defaults(self, platform=sys.platform, **env):
        """Every root that exists below the synthetic home."""
        system = SimpleNamespace(name="nt" if platform == "win32" else "posix", getenv=os.getenv, walk=os.walk)
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP")}
        with mock.patch.object(Path, "home", return_value=self.home), mock.patch.dict(os.environ, dict(keep, **env), clear=True), \
                mock.patch.object(workbuddy, "os", system), mock.patch.object(workbuddy, "sys", SimpleNamespace(platform=platform)), \
                mock.patch.object(workbuddy.shutil, "which", return_value=None):
            roots = collect.defaults() + [(name, collect.real(p)) for name, p in workbuddy.defaults()]
        self.assertEqual(len(roots), len(set(roots)))
        return {(name, p.relative_to(self.home).as_posix()) for name, p in roots if p.exists()}

    def files(self, runtime, root, auto=True):
        stats = dict(errors=collections.Counter(), excluded=collections.Counter())
        found = collect._source_files(self.home/root, runtime, auto, stats)
        return [p.relative_to(self.home/root).as_posix() for p in found], stats

    def gather(self, *sources, auto=True):
        args = argparse.Namespace(year=2025, tz="UTC", source=None if auto else True, device="A", jobs=1)
        calls = []
        events, coverage = collect.gather(args, timezone.utc, [(n, self.home/p) for n, p in sources], None, calls)
        return usage.aggregate(calls, 2025, timezone.utc), [e["text"] for e in events], coverage

    def test_moved_and_older_homes_are_all_read(self):
        for name in ("codex 主目录/sessions", ".codex/sessions", "claude/projects", ".claude/projects", ".config/claude/projects",
                     ".cc-mirror/work/config/projects", ".openclaw/agents/main/agent/codex-home/sessions", ".clawdbot/agents",
                     "gem/.gemini/tmp", ".gemini/antigravity-cli/conversations", ".kimi/sessions", ".pi/agent/sessions", "pi/sessions"):
            (self.home/name).mkdir(parents=True)
        found = self.defaults(CODEX_HOME=str(self.home/"codex 主目录"), CLAUDE_CONFIG_DIR=str(self.home/"claude"),
                              GEMINI_CLI_HOME=str(self.home/"gem"), PI_CODING_AGENT_DIR=str(self.home/"pi"))
        self.assertLessEqual({("Codex", "codex 主目录"), ("Codex", ".codex"), ("Claude Code", "claude"), ("Claude Code", ".claude"),
                              ("Claude Code", ".config/claude"), ("Claude Code", ".cc-mirror/work/config"),
                              ("Codex", ".openclaw/agents/main/agent/codex-home"), ("OpenClaw", ".clawdbot"),
                              ("Gemini CLI", "gem"), ("Gemini CLI", "gem/.gemini"), ("Antigravity CLI", ".gemini/antigravity-cli"),
                              ("Kimi Code", ".kimi"), ("Pi", ".pi/agent"), ("Pi", "pi")}, found)

    def test_each_system_keeps_editors_elsewhere(self):
        extension = "User/globalStorage/saoudrizwan.claude-dev/tasks"
        for platform, folder in CONFIG.items():
            with self.subTest(platform):
                for app in ("Code", "Code - Insiders", "VSCodium", "Cursor"):
                    (self.home/folder/app/extension).mkdir(parents=True, exist_ok=True)
                (self.home/".vscode-server/data"/extension).mkdir(parents=True, exist_ok=True)
                (self.home/"VS Code/data/user-data"/extension).mkdir(parents=True, exist_ok=True)
                self.write(folder + "/Cursor/User/globalStorage/state.vscdb")
                session = folder + "/Claude/local-agent-mode-sessions/a/b/local_c/.claude"
                (self.home/session/"projects").mkdir(parents=True, exist_ok=True)
                env = dict(APPDATA=str(self.home/folder)) if platform == "win32" else {}
                found = self.defaults(platform, **env)
                self.assertLessEqual({("Cline", f"{folder}/{app}/{extension}") for app in ("Code", "Code - Insiders", "VSCodium", "Cursor")}
                                     | {("Cline", ".vscode-server/data/" + extension), ("Claude Code", session),
                                        ("Cursor", folder + "/Cursor/User/globalStorage/state.vscdb")}, found)
                self.assertEqual(("Cline", "VS Code/data/user-data/" + extension) in found, platform != "darwin")

    def test_stores_that_replaced_or_joined_others(self):
        for name in ("xdg/opencode/opencode-stable.db", "xdg/kiro-cli/data.sqlite3", ".workbuddy/workbuddy.db", ".hermes/state.db",
                     ".hermes/profiles/work/state.db", ".copilot/session-store.db", "xdg/opencode/opencode.db.bak"):
            self.write(name)
        for name in (".kiro/sessions/cli", ".workbuddy/projects", ".copilot/session-state", ".dsh/sessions", "xdg/opencode/storage",
                     "scale/cursor-cache"):
            (self.home/name).mkdir(parents=True)
        found = self.defaults("linux", XDG_DATA_HOME=str(self.home/"xdg"), TOKSCALE_CONFIG_DIR=str(self.home/"scale"))
        self.assertLessEqual({("OpenCode", "xdg/opencode/opencode-stable.db"), ("Kiro", "xdg/kiro-cli/data.sqlite3"),
                              ("Kiro", ".kiro/sessions/cli"), ("WorkBuddy", ".workbuddy/workbuddy.db"),
                              ("WorkBuddy", ".workbuddy/projects"), ("Hermes", ".hermes/state.db"),
                              ("Hermes", ".hermes/profiles/work/state.db"), ("GitHub Copilot", ".copilot/session-store.db"),
                              ("GitHub Copilot", ".copilot/session-state"), ("DeepSeek Harness", ".dsh/sessions"),
                              ("Cursor", "scale/cursor-cache")}, found)
        self.assertNotIn(("OpenCode", "xdg/opencode/storage"), found)  # Migrated into the database.

    def test_opencode_files_left_by_an_interrupted_move(self):
        env = dict(XDG_DATA_HOME=str(self.home/"xdg"), OPENCODE_DB="mine.db")
        for name in ("opencode/storage/message/ses_a/msg_1.json", "opencode/storage/message/ses_a/msg_2.json",
                     "opencode/mine.db", "mimocode/mimocode-nightly.db"):
            self.write("xdg/" + name)
        database, storage = self.home/"xdg/opencode/opencode.db", ("OpenCode", "xdg/opencode/storage")
        for ident, left in (("msg_1", True), ("msg_2", False)):
            with closing(sqlite3.connect(database)) as db:
                db.execute("CREATE TABLE IF NOT EXISTS message(id)")
                db.execute("INSERT INTO message VALUES (?)", (ident,))
                db.commit()
            found = self.defaults("linux", **env)
            self.assertEqual(storage in found, left)
            files, _ = self.files("OpenCode", "xdg/opencode", auto=False)
            self.assertEqual(files, ["opencode.db"] + ["storage"] * left)
        self.assertLessEqual({("OpenCode", "xdg/opencode/mine.db"), ("OpenCode", "xdg/opencode/opencode.db"),
                              ("MiMo Code", "xdg/mimocode/mimocode-nightly.db")}, found)

    def test_files_of_each_assistant(self):
        for ext in ("jsonl", "jsonl.1", "jsonl.gz", "jsonl.zst", "ndjson.zstd"):
            self.write(f".codex/sessions/2025/03/01/{ext.replace('.', '-')}.{ext}")
        for name in ("sessions/upper.JSONL", "sessions/both.jsonl", "sessions/both.jsonl.zst", "archived_sessions/old.jsonl", "history.jsonl",
                     "state_5.sqlite", "sqlite/codex-dev.db", "logs_2.sqlite", "log/x.jsonl", "auth.json"):
            self.write(".codex/" + name)
        found, _ = self.files("Codex", ".codex")
        self.assertEqual(sorted(Path(p).name for p in found), sorted((
            "jsonl.jsonl", "jsonl-1.jsonl.1", "jsonl-gz.jsonl.gz", "jsonl-zst.jsonl.zst", "ndjson-zstd.ndjson.zstd",
            "upper.JSONL", "both.jsonl", "old.jsonl", "history.jsonl", "state_5.sqlite", "codex-dev.db")))
        # Project folders are named after paths. None of these words says anything about the files inside.
        for name in ("projects/-w-my-auth-service/a.jsonl", "projects/p/a/subagents/agent-token-check-1.jsonl", "projects/p/a/deep.jsonl",
                     "projects/p/a/tool-results/b.jsonl", "projects/p/a.jsonl.wakatime", "transcripts/c.jsonl", "history.jsonl",
                     "settings.json", "shell-snapshots/d.jsonl"):
            self.write(".claude/" + name)
        self.assertEqual(sorted(self.files("Claude Code", ".claude")[0]), [
            "history.jsonl", "projects/-w-my-auth-service/a.jsonl", "projects/p/a/subagents/agent-token-check-1.jsonl", "transcripts/c.jsonl"])
        found, stats = self.files("Claude Code", ".claude/projects", auto=False)
        self.assertNotIn("-w-my-auth-service/a.jsonl", found)
        self.assertEqual(stats["excluded"]["protected_or_linked_folders"], 1)
        for name in ("a.jsonl", "a.jsonl.reset.2025-03-01T00-00-00.000Z", "a.jsonl.deleted.1", "a.jsonl.bak", "sessions.json", "a.trajectory.jsonl",
                     "a.checkpoint.01234567-89ab-cdef-0123-456789abcdef.jsonl"):
            self.write(".openclaw/agents/main/sessions/" + name)
        self.write(".openclaw/agents/main/agent/openclaw-agent.sqlite")
        self.write(".openclaw/agents/main/agent/auth-profiles.json")
        found = {Path(p).name for p in self.files("OpenClaw", ".openclaw")[0]}
        self.assertLessEqual({"a.jsonl", "a.jsonl.reset.2025-03-01T00-00-00.000Z", "a.jsonl.deleted.1", "openclaw-agent.sqlite"}, found)
        self.assertFalse({"auth-profiles.json", "a.checkpoint.01234567-89ab-cdef-0123-456789abcdef.jsonl"} & found)

    def test_linked_home_is_followed_but_links_inside_are_not(self):
        reply = dict(type="assistant", timestamp=TS, requestId="r", message=dict(id="m", role="assistant", usage=dict(input_tokens=5)))
        self.write("dotfiles/claude-config/projects/p/a.jsonl", reply)
        secret = self.write("elsewhere/b.jsonl", dict(reply, requestId="other"))
        link(self.home/".claude", self.home/"dotfiles/claude-config")
        link(self.home/"dotfiles/claude-config/projects/p/b.jsonl", secret)
        link(self.home/"dotfiles/claude-config/projects/q", secret.parent)
        found = [p for name, p in self.defaults() if name == "Claude Code"]
        self.assertEqual(found, ["dotfiles/claude-config"])
        self.assertEqual(self.gather(("Claude Code", found[0]))[0]["total"], 5)
        self.assertEqual(self.files("Claude Code", ".claude", auto=False)[1]["errors"]["unauthorized_or_link"], 1)

    @unittest.skipUnless(os.name == "nt", "NTFS only")
    def test_windows_junction_and_long_path(self):
        import _winapi
        reply = dict(type="assistant", timestamp=TS, requestId="r", message=dict(id="m", role="assistant", usage=dict(input_tokens=5)))
        self.write(".claude/projects/p/a.jsonl", reply)
        outside = self.write("outside/b.jsonl", dict(reply, requestId="other")).parent
        junction = self.home/".claude/projects/q"
        _winapi.CreateJunction(str(outside), str(junction))
        self.assertTrue(logs.linked(junction))
        self.assertEqual(self.files("Claude Code", ".claude")[0], ["projects/p/a.jsonl"])
        # Read a path over 260 characters where the system allows it. Otherwise report it.
        deep = "\\\\?\\" + str(self.home/".claude/projects"/("d" * 200))
        os.mkdir(deep)
        self.addCleanup(shutil.rmtree, deep)
        with open(deep + "\\" + "s" * 60 + ".jsonl", "w", encoding="utf-8") as stream:
            stream.write(json.dumps(dict(reply, requestId="long")) + "\n")
        tokens, _, coverage = self.gather(("Claude Code", ".claude"))
        self.assertEqual(tokens["total"] // 5 + coverage["usage"]["unreadFiles"], 2)

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "Needs POSIX permissions")
    def test_unreadable_folder_is_reported(self):
        reply = dict(type="assistant", timestamp=TS, message=dict(id="m", role="assistant", usage=dict(input_tokens=5)))
        self.write(".claude/projects/open/a.jsonl", reply)
        locked = self.write(".claude/projects/locked/a.jsonl", reply).parent
        locked.chmod(0)
        try:
            tokens, _, coverage = self.gather(("Claude Code", ".claude"))
        finally:
            locked.chmod(0o700)
        self.assertEqual((tokens["total"], tokens["unreadLogs"], coverage["usage"]["unreadFiles"]), (5, 1, 1))

    def openclaw(self, name, packed=True, windows="session_windows"):
        def message(ident, role, **fields):
            return dict(type="message", id=ident, timestamp=TS, message=dict(fields, role=role))
        rows = [("main", message("1", "user", content="查一下库存")), ("main", message("2", "assistant", usage=dict(totalTokens=10))),
                ("main", message("3", "user", content="[cron:daily] report")), ("main", message("4", "assistant", usage=dict(totalTokens=20))),
                ("sub", message("5", "user", content="子任务")), ("sub", message("6", "assistant", usage=dict(totalTokens=30))),
                ("tg", message("7", "user", content="别人发来的")), ("tg", message("8", "assistant", usage=dict(totalTokens=40))),
                ("gone", message("9", "assistant", usage=dict(totalTokens=50)))]
        path = self.home/name
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"CREATE TABLE {windows}(session_id,session_key,spawned_by)")
            db.executemany(f"INSERT INTO {windows} VALUES (?,?,?)", [
                ("main", "agent:main:main", None), ("sub", "agent:main:x", "agent:main:main"), ("tg", "agent:main:telegram:direct:1", None)])
            db.execute("CREATE TABLE transcript_events(session_id,seq,event_json,event_zstd,event_utf8_bytes,created_at)")
            for seq, (sid, row) in enumerate(rows):
                raw = json.dumps(row, ensure_ascii=False).encode()
                small = packed and seq % 2 == 1
                db.execute("INSERT INTO transcript_events VALUES (?,?,?,?,?,1)", (
                    sid, seq, None if small else raw.decode(), frame(raw) if small else None, len(raw) if small else None))
            db.execute("CREATE TABLE session_transcript_archives(session_id,archive_blob,created_at)")
            closed = json.dumps(message("10", "assistant", usage=dict(totalTokens=60))).encode() + b"\n"
            db.execute("INSERT INTO session_transcript_archives VALUES ('closed',?,1)", (frame(closed) if packed else closed,))
            db.commit()
        return name

    def test_openclaw_database_counts_every_session(self):
        for name, fields in (("plain/openclaw-agent.sqlite", dict(packed=False, windows="sessions")), ("packed/openclaw-agent.sqlite", {})):
            if name.startswith("packed") and not decoder():
                continue
            with self.subTest(name):
                tokens, texts, coverage = self.gather(("OpenClaw", self.openclaw(name, **fields)), auto=False)
                self.assertEqual(coverage["sources"][0]["errors"], {})
                self.assertEqual((tokens["total"], tokens["automaticTokens"], tokens["subagentTokens"]), (210, 20, 30))
                self.assertEqual(texts, ["查一下库存"])

    def test_openclaw_database_without_decoder_or_with_damage(self):
        name = self.openclaw("openclaw-agent.sqlite")
        with mock.patch.dict(sys.modules, {n: None for n in ("compression.zstd", "backports.zstd", "zstandard")}), \
                mock.patch.object(logs, "_command", lambda: None):
            tokens, texts, coverage = self.gather(("OpenClaw", name), auto=False)
        self.assertEqual((tokens["total"], tokens["unreadLogs"], texts), (50, 1, ["查一下库存"]))
        self.assertEqual(coverage["sources"][0]["errors"], {"ZstdDecoderMissing": 1})
        with closing(sqlite3.connect(self.home/name)) as db:
            db.execute("UPDATE transcript_events SET event_zstd=NULL, event_json='{' WHERE seq=1")
            db.execute("DELETE FROM transcript_events WHERE event_zstd IS NOT NULL")
            db.execute("DELETE FROM session_transcript_archives")
            db.commit()
        found = clawdb.read_db(self.home/name)
        self.assertEqual(next(found)["text"], "查一下库存")
        with self.assertRaises(clawdb.PartialOpenClawHistory):
            list(found)


if __name__ == "__main__":
    unittest.main()
