"""Synthetic, local-only integration fixtures for optional token sources."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import render

TS = "2025-12-02T00:00:00Z"
MS = 1764633600000


class SourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.write("user.jsonl", dict(role="user", text="hello", timestamp=TS))
        self.args = ["--source", "demo=user.jsonl"]

    def write(self, name, *rows):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))

    def prepare(self, *args, fail=False):
        cmd = [sys.executable, "-B", SCRIPTS/"prepare.py", "--work", "work", "--year", "2025",
               "--tz=+08:00", *self.args, *args]
        result = subprocess.run(cmd, cwd=self.root, capture_output=True, timeout=30)
        if fail:
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        stats = json.loads((self.root/"work/analysis/stats.json").read_bytes())
        self.assertEqual(stats["messages"], 1)
        return render.validate_stats(stats).get("tokens")

    def test_buddy_fallback_and_cache(self):
        with closing(sqlite3.connect(self.root/"workbuddy.db")) as db:
            db.execute("CREATE TABLE session_usage(session_id, used, updated_at)")
            db.executemany("INSERT INTO session_usage VALUES (?,?,?)",
                           [("private", 900, MS), ("other", 13, MS)])
            db.commit()
        self.args += ["--source", "workbuddy=workbuddy.db"]
        self.assertEqual(self.prepare()["total"], 913)
        provider = dict(messageId="private-provider-id", rawUsage=dict(prompt_tokens=10, completion_tokens=2,
                         total_tokens=12, prompt_cache_hit_tokens=9))
        row = dict(type="function_call", timestamp=MS, sessionId="private", providerData=provider)
        self.write("projects/example/main.jsonl", row, dict(row, type="message", role="assistant"),
                   dict(row, status="running", providerData=dict(usage=dict(inputTokens=500))))
        self.args += ["--source", "workbuddy=projects"]
        stats = self.prepare()
        self.assertTrue(stats["workbuddySummary"])
        self.assertEqual(stats["agents"], {"WorkBuddy":25})
        self.assertEqual(stats, self.prepare())
        self.assertNotIn("private", (self.root/"work/local/usage.jsonl").read_text())

    def test_native_formats(self):
        task = dict(type="say", say="api_req_started", ts=MS,
                    text=json.dumps(dict(tokensIn=10, tokensOut=2, cacheReads=5, cacheWrites=1)))
        data = {
            "CodeBuddy": (dict(type="message", role="assistant", timestamp=MS,
                               message=dict(usage=dict(cachedMissTokens=3, cacheTokens=5, outputTokens=2))), 10),
            "Qoder": (dict(type="assistant", timestamp=TS, message=dict(usage=dict(input_tokens=20,
                       output_tokens=5,cache_read_input_tokens=3))), 28),
            "OpenCode": (dict(info=dict(role="assistant", time=dict(created=MS), tokens=dict(
                         input=3, output=4, reasoning=1, cache=dict(read=10,write=2)))), 20),
            "Pi": (dict(type="message", timestamp=TS, message=dict(role="assistant",
                    usage=dict(input=4, output=5, cacheWrite=1, totalTokens=10))), 10),
            "Cursor": (dict(usageEventsDisplay=[dict(timestamp=str(MS), tokenUsage=dict(
                        inputTokens="3", cacheWriteTokens=7, cacheReadTokens=4, outputTokens=2))]), 16),
            "Trae": ([dict(session_id="a", usage_time=MS//1000, extra_info=dict(
                     input_token=3, output_token=4, cache_write_token=1,cache_read_token=2))], 10),
            "Cline": ([task], 18), "Kilo Code": ([task],12), "Roo Code": ([task],12),
            "Kiro": (dict(session_state=dict(conversation_metadata=dict(user_turn_metadatas=[
                     dict(input_token_count=5, output_token_count=6, end_timestamp=MS)]))), 11),
            "Antigravity CLI": (dict(type="PLANNER_RESPONSE", step_index=3, created_at=TS,
                                 input_tokens=100, cache_read_tokens=20, output_tokens=9, thinking_output_tokens=3),129),
            "Qwen Code": (dict(type="assistant", timestamp=TS, usageMetadata=dict(
                          promptTokenCount=10,candidatesTokenCount=5,thoughtsTokenCount=2,totalTokenCount=15)),15),
            "Amp": (dict(messages=[dict(role="assistant", usage=dict(
                    timestamp=TS, inputTokens=5, outputTokens=4,cacheReadInputTokens=4))]),13),
            "Junie": (dict(timestampMs=MS, event=dict(agentEvent=dict(kind="LlmResponseMetadataEvent",
                      modelUsage=[dict(inputTokens=2, outputTokens=1),dict(inputTokens=5,outputTokens=1)]))),9),
            "Command Code": (dict(type="message",timestamp=TS,message=dict(role="assistant"),
                             usage=dict(inputTokens=5, outputTokens=2, cacheReadTokens=4)),7)
        }
        for i,(name,(row,_)) in enumerate(data.items()):
            self.write(f"s{i}.json",row)
            self.args.extend(["--source", f"{name}=s{i}.json"])
        stats = self.prepare("--jobs", "2")
        self.assertEqual(stats["agents"], {k:v[1] for k,v in data.items()})
        self.assertIn("15 个助手轮番上场", render.token_page(stats)["body"])  # None of these rows has a model.

    def test_sqlite_and_exports(self):
        with closing(sqlite3.connect(self.root/"sample.db")) as db:
            db.execute("CREATE TABLE assistant_usage_events(id,session_id,created_at,input_tokens,output_tokens,cache_read_tokens)")
            db.execute("INSERT INTO assistant_usage_events VALUES ('x','y',?,10,4,6)",(TS,))
            db.execute("CREATE TABLE message(id,session_id,time_created,data)")
            db.execute("INSERT INTO message VALUES ('m','s',?,?)",(MS,json.dumps(dict(
                role="assistant",tokens=dict(input=10,output=3,cache=dict(read=1))))))
            db.commit()
        for name in ("copilot","opencode","kilo","micode"):
            self.args.extend(["--source",name+"=sample.db"])
        (self.root/"usage.csv").write_text("Date,Model,Total Tokens\n"+TS+",demo,34\n")
        (self.root/"ext.log").write_text('[2025/12/2 16:56:02.200] [info] [AgentReporter] [a] '
                                         'Agent execution successful with usage: {"totalTokens":100}\n')
        stats = self.prepare("--source","cursor=usage.csv","--source","workbuddy=ext.log")
        self.assertEqual(stats["agents"], {"GitHub Copilot":14, "OpenCode":14, "Kilo CLI":14,
                                          "MiMo Code":14, "Cursor":34, "WorkBuddy":100})

    def test_kiro_database_cline_cli_and_qoder(self):
        with closing(sqlite3.connect(self.root/"kiro.sqlite3")) as db:
            db.execute("CREATE TABLE conversations_v2(conversation_id,value)")
            meta = dict(request_start_timestamp_ms=MS, token_usage=dict(input_tokens=15,output_tokens=3))
            db.execute("INSERT INTO conversations_v2 VALUES ('conv',?)",
                       (json.dumps(dict(history=[dict(request_metadata=meta)])),))
            db.commit()
        self.write("cli.json", dict(messages=[dict(ts=MS, role="assistant",
                   metrics=dict(inputTokens=12, cacheReadTokens=8,outputTokens=3))]))
        self.write("qoder.jsonl", dict(type="assistant", timestamp=TS, message=dict(id="m",usage=dict(
                   input_tokens=200,cache_read_input_tokens=190,context_usage_ratio=0.5,output_tokens=13))))
        totals = self.prepare("--source","kiro=kiro.sqlite3","--source","cline=cli.json",
                              "--source","qoder-cn=qoder.jsonl")
        self.assertEqual(totals["agents"], {"Kiro":18, "Cline":15, "Qoder":213})

    def test_scoped_discovery(self):
        self.write(".workbuddy/projects/project/session.jsonl",
                   dict(role="user", type="message", timestamp=MS, text="local user"),
                   dict(role="assistant", type="message", timestamp=MS, message=dict(usage=dict(input_tokens=9))))
        self.write(".codebuddy/projects/project/session.jsonl",
                   dict(type="function_call",timestamp=MS,providerData=dict(usage=dict(inputTokens=10))))
        self.write(".qwen/projects/id/chats/a.jsonl",dict(type="assistant",timestamp=TS,
                   usageMetadata=dict(totalTokenCount=11)))
        self.write(".qwen/projects/id/no.jsonl",dict(type="assistant",timestamp=TS,
                   usageMetadata=dict(totalTokenCount=999)))
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP")}
        env.update(HOME=str(self.root), USERPROFILE=str(self.root))
        subprocess.run([sys.executable, "-B", SCRIPTS/"prepare.py", "--work", "auto", "--year","2025"],
                       env=env, cwd=self.root, check=True, capture_output=True, timeout=30)
        tokens = json.loads((self.root/"auto/analysis/stats.json").read_bytes())["tokens"]
        self.assertEqual(tokens["agents"], {"WorkBuddy":9, "CodeBuddy":10, "Qwen Code":11})
        self.assertIsNone(self.prepare())

    def test_graph_replaces_local_usage_and_hides_untrusted_labels(self):
        self.write("local.jsonl", dict(timestamp=TS, role="assistant", usage=dict(input_tokens=500)))
        self.args.extend(["--source", "cc=local.jsonl"])
        self.assertEqual(self.prepare()["total"],500)
        item = dict(date="2025-02-03", totals=dict(tokens=19), clients=[
            dict(client="workbuddy",tokens=dict(input=1,output=2,cacheRead=3,cacheWrite=4,reasoning=5)),
            dict(client="private-client",tokens=dict(input=4),modelId="private-model")])
        self.write("graph.json",dict(contributions=[item]))
        stats = self.prepare("--tokscale","graph.json")
        self.assertEqual(stats["agents"], {"WorkBuddy":15,"其他助手":4})
        self.assertEqual(stats["peakDay"], "2025-02-03")
        self.assertEqual(stats["source"], "tokscale")
        self.assertNotIn("private", json.dumps(stats))
        self.write("graph.json",dict(contributions=[item,item]))
        self.prepare("--tokscale","graph.json",fail=True)
        item["totals"]["tokens"] = 1
        self.write("graph.json",dict(contributions=[item]))
        self.prepare("--tokscale","graph.json",fail=True)
