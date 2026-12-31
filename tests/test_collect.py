"""tests/test_collect.py — collector contract + reliability tests.

Run with (stdlib only, no third-party deps):

    python3 -m unittest discover -s tests -v

Every test builds temporary SQLite fixtures; none touch the real
~/.local/share/opencode/opencode.db. `collect.DB_PATH` is left alone except
where the test explicitly redirects it, and the module-level caches are
pointed at a tempdir via _reset_env() so tests never read/write the user's
~/.cache/tbrn.oc-plugin either.
"""

import json
import os
import sqlite3
import sys
import time
from datetime import date, datetime
from pathlib import Path
import tempfile
import unittest
from io import StringIO
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import collect  # noqa: E402

V2_SESSION_DDL = """
CREATE TABLE session_v2 (
  id TEXT, project_id TEXT, workspace_id TEXT, parent_id TEXT,
  fork_session_id TEXT, slug TEXT, directory TEXT, path TEXT, title TEXT,
  version TEXT, share_url TEXT, summary_additions INT, summary_deletions INT,
  summary_files INT, summary_diffs TEXT, metadata TEXT, cost REAL,
  tokens_input INT, tokens_output INT, tokens_reasoning INT,
  tokens_cache_read INT, tokens_cache_write INT, revert INT, permission TEXT,
  agent TEXT, model TEXT, time_created INT, time_updated INT,
  time_compacting INT, time_archived INT, time_suspended INT,
  resume_attempts INT, time_idle INT, time_viewed TEXT, idle_outcome TEXT,
  time_busy INT)
"""
V2_MESSAGE_DDL = """
CREATE TABLE session_message (
  id TEXT, session_id TEXT, type TEXT, seq INT,
  time_created INT, time_updated INT, data TEXT)
"""
LEGACY_SESSION_DDL = """
CREATE TABLE session (
  id TEXT, model TEXT, agent TEXT, parent_id TEXT, cost REAL,
  tokens_input INT, tokens_output INT, tokens_cache_read INT,
  tokens_cache_write INT, summary_additions INT, summary_deletions INT,
  time_created INT, project_id TEXT)
"""
LEGACY_PART_DDL = """
CREATE TABLE part (session_id TEXT, data TEXT, time_created INT, time_updated INT)
"""


class CollectorTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.temp = Path(self._tmp.name)
        self.cache = self.temp / "cache"
        self.addCleanup(self._tmp.cleanup)
        self.mock_vars = mock.patch.multiple(collect, CACHE_DIR=self.cache,
                                             DB_PATH=self.temp / "missing.db")
        self.mock_vars.start()
        self.addCleanup(self.mock_vars.stop)

    def fixture(self, name="fixture.db"):
        return self.temp / name

    # ---- fixture builders -------------------------------------------------
    def v2_db(self, sessions=(), messages=(), with_part=True):
        db = self.fixture()
        c = sqlite3.connect(db)
        c.execute(V2_SESSION_DDL)
        c.execute(V2_MESSAGE_DDL)
        if with_part:
            c.execute(LEGACY_PART_DDL)  # real DBs still carry it, but empty
        for row in sessions:
            c.execute(
                "INSERT INTO session_v2 VALUES (%s)" % ",".join("?" * 36), row)
        for mid, sid, typ, data in messages:
            c.execute(
                "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                (mid, sid, typ, 0, 0, 0, data))
        c.commit()
        c.close()
        return db

    def legacy_db(self, sessions=(), parts=()):
        db = self.fixture()
        c = sqlite3.connect(db)
        c.execute(LEGACY_SESSION_DDL)
        c.execute(LEGACY_PART_DDL)
        for row in sessions:
            c.execute(
                "INSERT INTO session VALUES (%s)" % ",".join("?" * 13), row)
        for sid, data in parts:
            c.execute(
                "INSERT INTO part (session_id, data) VALUES (?,?)", (sid, data))
        c.commit()
        c.close()
        return db

    def v2_row(self, **kw):
        base = dict(
            id="s1", project_id="p1", workspace_id="w1", parent_id=None,
            fork_session_id=None, slug="slug", directory="/d", path="/p",
            title="t", version="1", share_url=None,
            summary_additions=5, summary_deletions=2, summary_files=1,
            summary_diffs=None, metadata=None, cost=1.0,
            tokens_input=100, tokens_output=50, tokens_reasoning=20,
            tokens_cache_read=10, tokens_cache_write=5,
            revert=0, permission=None, agent="build",
            model='{"id":"qwen-x","providerID":"prov"}',
            time_created=1793300000000, time_updated=1793300001000,
            time_compacting=None, time_archived=None, time_suspended=None,
            resume_attempts=0, time_idle=None, time_viewed=None,
            idle_outcome=None, time_busy=None)
        base.update(kw)
        return tuple(base[k] for k in (
            "id", "project_id", "workspace_id", "parent_id", "fork_session_id",
            "slug", "directory", "path", "title", "version", "share_url",
            "summary_additions", "summary_deletions", "summary_files",
            "summary_diffs", "metadata", "cost", "tokens_input",
            "tokens_output", "tokens_reasoning", "tokens_cache_read",
            "tokens_cache_write", "revert", "permission", "agent", "model",
            "time_created", "time_updated", "time_compacting", "time_archived",
            "time_suspended", "resume_attempts", "time_idle", "time_viewed",
            "idle_outcome", "time_busy"))

    def legacy_row(self, **kw):
        base = dict(
            id="l1", model='{"id":"m1","providerID":"prov"}', agent="docs",
            parent_id=None, cost=0.5, tokens_input=11, tokens_output=2,
            tokens_cache_read=3, tokens_cache_write=1,
            summary_additions=4, summary_deletions=1,
            time_created=1793300000000, project_id="proj")
        base.update(kw)
        return tuple(base[k] for k in (
            "id", "model", "agent", "parent_id", "cost", "tokens_input",
            "tokens_output", "tokens_cache_read", "tokens_cache_write",
            "summary_additions", "summary_deletions", "time_created",
            "project_id"))


class TestV2Path(CollectorTestCase):
    def test_v2_fixture_counts_tokens_including_reasoning(self):
        db = self.v2_db(sessions=[self.v2_row()])
        r = collect.build_record(db_path=db, show_names=True)
        self.assertEqual(r["allTime"]["tokens"], 185)  # 100+50+20+10+5
        self.assertEqual(r["allTime"]["sessions"], 1)
        self.assertEqual(r["allTime"]["cost"], 1.0)

    def test_v2_tools_read_message_content_name_field(self):
        data = json.dumps({"agent": "build", "content": [
            {"type": "tool", "name": "edit"},
            {"type": "tool", "name": "edit"},
            {"type": "tool", "name": "shell"},
            {"type": "text", "text": "done"},
        ]})
        db = self.v2_db(
            sessions=[self.v2_row()],
            messages=[("m1", "s1", "assistant", data)])
        r = collect.build_record(db_path=db, show_names=True)
        tools = {t["name"]: t["calls"] for t in r["tools"]}
        self.assertEqual(tools, {"edit": 2, "shell": 1})

    def test_empty_v2_with_legacy_history_falls_back_to_legacy(self):
        db = self.fixture()
        c = sqlite3.connect(db)
        c.execute(V2_SESSION_DDL)
        c.execute(V2_MESSAGE_DDL)
        c.execute(LEGACY_SESSION_DDL)
        c.execute(LEGACY_PART_DDL)
        c.execute("INSERT INTO session VALUES (%s)" % ",".join("?" * 13),
                  self.legacy_row())
        c.commit()
        c.close()
        r = collect.build_record(db_path=db, show_names=True)
        self.assertEqual(r["allTime"]["sessions"], 1)
        self.assertEqual(r["allTime"]["tokens"], 17)
        self.assertEqual(r["agents"], [{"name": "docs", "sessions": 1}])

    def test_dispatch_uses_parent_agent_name(self):
        sessions = [
            self.v2_row(id="parent", agent="build"),
            self.v2_row(id="child1", agent="coder", parent_id="parent"),
            self.v2_row(id="child2", agent="tester", parent_id="parent"),
        ]
        db = self.v2_db(sessions=sessions)
        r = collect.build_record(db_path=db, show_names=True)
        disp = {(d["from"], d["to"]): d["count"] for d in r["dispatch"]}
        self.assertEqual(disp, {("build", "coder"): 1, ("build", "tester"): 1})

    def test_agent_split_top_level_vs_children(self):
        sessions = [
            self.v2_row(id="top", agent="build"),
            self.v2_row(id="sub", agent="coder", parent_id="top"),
        ]
        db = self.v2_db(sessions=sessions)
        r = collect.build_record(db_path=db, show_names=True)
        self.assertEqual([(a["name"], a["sessions"]) for a in r["agents"]],
                         [("build", 1)])
        self.assertEqual([(a["name"], a["sessions"]) for a in r["subagents"]],
                         [("coder", 1)])


class TestStatsOverlay(CollectorTestCase):
    def fake_cli(self, script):
        path = self.temp / "opencode"
        path.write_text("#!/bin/sh\n" + script + "\n")
        path.chmod(0o700)
        return mock.patch.dict(os.environ, {"PATH": str(self.temp)})

    def test_cli_separate_and_cached(self):
        db = self.v2_db(sessions=[self.v2_row()])
        data = json.dumps({"sessions": 618, "prompts": 4321, "steps": 8642,
                           "streak": 22, "activeDays": 30, "cost": 14.94,
                           "tokens": {"input": 10, "cache": {"read": 20}},
                           "unused": "PRIVATE_CANARY"})
        with mock.patch.object(collect, "DB_PATH", db), self.fake_cli(f"printf '%s' '{data}'"):
            original = collect.build_record(use_cli=True)
            warm = collect.build_record(use_cli=True)
            fresh = collect.build_record(use_cli=True, fresh=True)
        self.assertEqual(original["allTime"]["sessions"], 1)
        self.assertEqual(original["stats"]["sessions"], 1)
        self.assertEqual(original["stats"]["activeDays"], 1)
        self.assertEqual(original["stats"]["bestStreak"], 1)
        self.assertEqual(original["stats"]["oc_sessions"], 618)
        self.assertEqual(original["stats"]["oc_cost"], 14.94)
        self.assertEqual(original["source"]["cli"], "available")
        self.assertEqual(warm["source"]["cli"], "cached")
        self.assertEqual(fresh["source"]["cli"], "available")
        self.assertNotIn("PRIVATE_CANARY", (self.cache / "stats-v4.json").read_text())

    def test_failures_keep_local_data(self):
        db = self.v2_db(sessions=[self.v2_row()])
        cases = (("exit 2", "cli_failed"), ("printf 'bad-json'", "cli_invalid"),
                 ("printf '{\"sessions\":true}'", "cli_invalid"),
                 ("sleep() { while :; do :; done; }; sleep", "cli_timeout"))
        with mock.patch.multiple(collect, DB_PATH=db, CLI_SECONDS=.2):
            for script, reason in cases:
                with self.subTest(reason=reason), self.fake_cli(script):
                    observed = collect.build_record(use_cli=True, fresh=True)
                    self.assertEqual(observed["status"], "partial")
                    self.assertEqual(observed["reason"], reason)
                    self.assertEqual(observed["allTime"]["tokens"], 185)
            (self.temp / "opencode").unlink()
            with mock.patch.dict(os.environ, {"PATH": str(self.temp)}):
                observed = collect.build_record(use_cli=True)
                self.assertEqual(observed["reason"], "cli_missing")
                self.assertEqual(observed["allTime"]["sessions"], 1)

    def test_does_not_mix_project_empty_or_explicit_fixture_scope(self):
        db = self.v2_db()
        with mock.patch.object(collect, "DB_PATH", db), mock.patch.object(collect, "get_cli") as cli:
            self.assertEqual(collect.build_record(use_cli=True)["status"], "empty")
            cli.assert_not_called()

    def test_filtered_usage_does_not_include_tools_or_cli_from_other_projects(self):
        db = self.v2_db(
            sessions=[self.v2_row(id="one", project_id="p1"),
                      self.v2_row(id="two", project_id="p2")],
            messages=[("m1", "one", "assistant", '{"content":[{"type":"tool","name":"edit"}]}'),
                      ("m2", "two", "assistant", '{"content":[{"type":"tool","name":"read"}]}')])
        with mock.patch.object(collect, "DB_PATH", db), mock.patch.object(collect, "get_cli") as cli:
            observed = collect.build_record(project_id="p1", use_cli=True)
            self.assertEqual(observed["tools"], [{"name": "edit", "calls": 1}])
            self.assertEqual(observed["allTime"]["sessions"], 1)
            self.assertEqual(observed["source"]["scope"], "project")
            cli.assert_not_called()


class TestLegacyPath(CollectorTestCase):
    def test_legacy_fixture(self):
        data = '{"type":"tool","tool":"edit","callID":"c1","state":{"input":{"filePath":"/a/b"}}}'
        db = self.legacy_db(sessions=[self.legacy_row()], parts=[("l1", data)])
        r = collect.build_record(db_path=db, show_names=True)
        self.assertEqual(r["allTime"]["tokens"], 17)
        self.assertEqual(r["tools"], [{"name": "edit", "calls": 1}])


class TestFailureHandling(CollectorTestCase):
    def test_missing_db_yields_zero_state(self):
        r = collect.build_record(db_path=self.fixture("missing.db"))
        self.assertEqual(r["allTime"]["sessions"], 0)
        self.assertEqual(r["stats"]["activeDays"], 0)
        self.assertEqual(len(r["hours"]), 24)
        self.assertEqual((r["status"], r["reason"]), ("unavailable", "db_missing"))

    def test_corrupt_db_yields_zero_state_not_crash(self):
        db = self.fixture()
        with open(db, "w") as f:
            f.write("this is not a database")
        r = collect.build_record(db_path=db, show_names=True)
        self.assertEqual(r["allTime"]["sessions"], 0)
        self.assertEqual(r["stats"]["activeDays"], 0)  # genuine zeros, no overlay
        self.assertEqual((r["status"], r["reason"]), ("error", "db_corrupt"))

    def test_empty_db_reports_genuine_zeros_no_overlay_leak(self):
        db = self.v2_db()
        r = collect.build_record(db_path=db, show_names=True)
        self.assertEqual(r["allTime"]["sessions"], 0)
        self.assertEqual(r["stats"]["activeDays"], 0)
        self.assertIsNone(r["stats"]["oc_sessions"])

    def test_missing_tables_yield_zero_state(self):
        db = self.fixture()
        c = sqlite3.connect(db)
        c.commit()
        c.close()
        r = collect.build_record(db_path=db, show_names=True)
        self.assertEqual(r["allTime"]["sessions"], 0)

    def test_missing_part_table_degrades_to_empty_tools(self):
        db = self.fixture()
        c = sqlite3.connect(db)
        c.execute(LEGACY_SESSION_DDL)
        c.execute("INSERT INTO session VALUES (%s)" % ",".join("?" * 13),
                  self.legacy_row())
        c.commit()
        c.close()
        r = collect.build_record(db_path=db, show_names=True)
        self.assertEqual(r["tools"], [])
        self.assertEqual(r["allTime"]["sessions"], 1)

    def test_null_and_partial_rows_do_not_crash(self):
        sessions = [
            self.v2_row(id="a"),
            self.v2_row(id="b", model=None, agent=None, parent_id="missing",
                        cost=None, tokens_input=None, tokens_output=None,
                        tokens_reasoning=None, tokens_cache_read=None,
                        tokens_cache_write=None, summary_additions=None,
                        summary_deletions=None, time_created=0),
            self.v2_row(id="c", model="not-json{{{", time_created=-5),
        ]
        db = self.v2_db(sessions=sessions)
        r = collect.build_record(db_path=db, show_names=True)
        self.assertEqual(r["allTime"]["sessions"], 3)
        unknown = [m for m in r["models"] if m["name"] == "?"]
        self.assertEqual(unknown[0]["sessions"], 2)
        self.assertEqual(r["coverage"]["undated"], 2)
        self.assertFalse(r["coverage"]["complete"])
        self.assertEqual(r["allTime"]["datedTokens"], 185)
        self.assertEqual(len(r["daily"]), 1)



class TestAggregation(CollectorTestCase):
    def test_daily_buckets_and_streaks_match_dates(self):
        base = 1793200000000
        day_ms = 86400000
        sessions = [
            self.v2_row(id="d1", time_created=base),                    # day 0
            self.v2_row(id="d2", time_created=base + day_ms),           # day 1
            self.v2_row(id="d3", time_created=base + 2 * day_ms),       # day 2 (streak 3)
        ]
        db = self.v2_db(sessions=sessions)
        r = collect.build_record(db_path=db, show_names=True)
        self.assertEqual([d["sessions"] for d in r["daily"]], [1, 1, 1])
        self.assertGreaterEqual(r["stats"]["bestStreak"], 3)

    def test_hours_histogram_always_length_24(self):
        db = self.v2_db(sessions=[self.v2_row()])
        r = collect.build_record(db_path=db, show_names=True)
        self.assertEqual(len(r["hours"]), 24)
        self.assertEqual(sum(r["hours"]), 1)

    def test_provider_and_model_sums(self):
        sessions = [
            self.v2_row(id="a",
                        model='{"id":"m1","providerID":"prov"}'),
            self.v2_row(id="b",
                        model='{"id":"m2","providerID":"prov"}'),
        ]
        db = self.v2_db(sessions=sessions)
        r = collect.build_record(db_path=db, show_names=True)
        providers = {p["name"]: p["sessions"] for p in r["providers"]}
        self.assertEqual(providers, {"prov": 2})
        models = {m["id"]: m["sessions"] for m in r["models"]}
        self.assertEqual(set(models.values()), {1})


class TestOutputContract(CollectorTestCase):
    def test_main_emits_valid_json_even_on_corrupt_db(self):
        db = self.fixture()
        with open(db, "w") as f:
            f.write("junk")
        out = StringIO()
        with mock.patch("collect.DB_PATH", db), \
             mock.patch("sys.argv", ["collect.py"]), \
             mock.patch("sys.stdout", out):
            collect.main()
        r = json.loads(out.getvalue())
        self.assertEqual(r["schemaVersion"], 3)
        self.assertEqual((r["status"], r["reason"]), ("error", "db_corrupt"))
        self.assertEqual(r["projects"], [])
        self.assertIsNone(r["generatedAt"])

    def test_generated_at_is_utc_iso(self):
        db = self.v2_db(sessions=[self.v2_row()])
        r = collect.build_record(db_path=db, show_names=True)
        self.assertIn("+00:00", r["generatedAt"])
        os.unlink(db)


class TestSnapshots(CollectorTestCase):
    def test_multi_megabyte_tool_results_are_counted_without_cache_payloads(self):
        canary = "PRIVATE_LARGE_TOOL_RESULT"
        raw = json.dumps({"content": [{"type": "tool", "name": "read",
                                      "state": {"output": canary + "x" * (3 * 1024 * 1024)}}]})
        db = self.v2_db(sessions=[self.v2_row()], messages=[("m", "s1", "assistant", raw)])
        with mock.patch.object(collect, "MAX_TOOL_BYTES", 1024):
            limited = collect.build_record(db_path=db)
        self.assertEqual(limited["reason"], "tool_data")
        self.assertEqual(limited["allTime"]["sessions"], 1)
        # The same database must be rescanned when the reader budget changes.
        full = collect.build_record(db_path=db)
        self.assertEqual(full["status"], "ready")
        self.assertEqual(full["tools"], [{"name": "read", "calls": 1}])
        self.assertNotIn(canary, json.dumps(full))
        self.assertNotIn(canary, (self.cache / "tools-v4.json").read_text())

    def test_cache_invalidates_update_delete_and_replacement(self):
        def message(name):
            return json.dumps({"content": [{"type": "tool", "name": name}]})
        db = self.v2_db(sessions=[self.v2_row()], messages=[
            ("m1", "s1", "assistant", message("read")), ("m2", "s1", "assistant", message("bash"))])
        before = collect.build_record(db_path=db)
        self.assertEqual(collect.build_record(db_path=db)["tools"], before["tools"])
        self.assertTrue((self.cache / "tools-v4.json").is_file())
        with sqlite3.connect(db) as conn:
            conn.execute("UPDATE session_message SET data = ? WHERE id = 'm1'", (message("edit"),))
        after = collect.build_record(db_path=db)
        self.assertEqual(after["tools"], [{"name": "bash", "calls": 1}, {"name": "edit", "calls": 1}])
        with sqlite3.connect(db) as conn:
            conn.execute("DELETE FROM session_message WHERE id = 'm1'")
        self.assertEqual(collect.build_record(db_path=db)["tools"], [{"name": "bash", "calls": 1}])
        self.assertEqual(collect.build_record(db_path=db)["tools"], collect.build_record(db_path=db, show_names=True)["tools"])
        db.unlink()
        same_name = self.v2_db(sessions=[self.v2_row()], messages=[
            ("n1", "s1", "assistant", message("write"))])
        self.assertEqual(collect.build_record(db_path=same_name)["tools"], [{"name": "write", "calls": 1}])

    def test_optional_tool_timeout_keeps_session_totals(self):
        db = self.v2_db(sessions=[self.v2_row()])
        error = sqlite3.OperationalError("private diagnostics")
        error.sqlite_errorcode = sqlite3.SQLITE_INTERRUPT
        with mock.patch.object(collect, "tool_usage", side_effect=error):
            observed = collect.build_record(db_path=db)
        self.assertEqual((observed["status"], observed["reason"]), ("partial", "tool_timeout"))
        self.assertEqual(observed["allTime"]["tokens"], 185)
        self.assertIsNone(observed["source"]["calls"])
        self.assertNotIn("private diagnostics", json.dumps(observed))

    def test_wal_change_invalidates_cache(self):
        db = self.v2_db(sessions=[self.v2_row()])
        with sqlite3.connect(db) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            collect.build_record(db_path=db)
            conn.execute("INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                         ("new", "s1", "assistant", 0, 0, 0, '{"content":[{"type":"tool","name":"grep"}]}'))
            conn.commit()
            self.assertEqual(collect.build_record(db_path=db)["tools"], [{"name": "grep", "calls": 1}])

    def test_sqlite_io_uses_encoded_read_only_uri(self):
        db = self.v2_db(sessions=[self.v2_row()])
        weird = db.rename(db.with_name("sum #?.db"))
        before = weird.read_bytes()
        self.assertEqual(collect.build_record(db_path=weird)["allTime"]["sessions"], 1)
        self.assertEqual(weird.read_bytes(), before)

    def test_legacy_id_gap_is_partial_and_deduplicated(self):
        db = self.v2_db(sessions=[self.v2_row(id="s1")], with_part=False)
        with sqlite3.connect(db) as conn:
            conn.execute(LEGACY_SESSION_DDL)
            conn.execute("INSERT INTO session VALUES (" + ",".join("?" * 13) + ")", self.legacy_row(id="s1"))
            conn.execute("INSERT INTO session VALUES (" + ",".join("?" * 13) + ")", self.legacy_row(id="old"))
        observed = collect.build_record(db_path=db)
        self.assertEqual((observed["status"], observed["reason"]), ("partial", "migration_gap"))
        self.assertEqual(observed["allTime"]["sessions"], 1)
        self.assertFalse(observed["coverage"]["complete"])

    def test_busy_and_incompatible_are_typed(self):
        db = self.v2_db(sessions=[self.v2_row()])
        with sqlite3.connect(db) as conn:
            conn.execute("BEGIN EXCLUSIVE")
            self.assertEqual(collect.build_record(db_path=db)["reason"], "db_busy")
        with sqlite3.connect(db) as conn:
            conn.execute("ALTER TABLE session_v2 RENAME COLUMN tokens_input TO changed")
        self.assertEqual(collect.build_record(db_path=db)["reason"], "db_schema")

    def test_privacy_default_and_limited_names_mode(self):
        canary = "PRIVATE_CANARY"
        msg = json.dumps({"content": [{"type": "tool", "name": canary,
                                      "state": {"input": {"path": "/tmp/" + canary}}},
                                     {"type": "tool", "name": "<img>" + canary}]})
        db = self.v2_db(sessions=[self.v2_row(agent=canary, project_id=canary, title=canary,
                                             model=json.dumps({"id": canary, "providerID": canary}))],
                        messages=[("m", "s1", "assistant", msg)])
        result = collect.build_record(db_path=db)
        self.assertNotIn(canary, json.dumps(result))
        self.assertNotIn(canary, (self.cache / "tools-v4.json").read_text())
        self.assertEqual(result["models"][0]["name"], "Model 1")
        explicit = collect.build_record(db_path=db, show_names=True)
        self.assertEqual(explicit["models"][0]["name"], canary)
        self.assertNotIn("<img>", json.dumps(explicit))
        self.assertEqual(explicit["projects"], [])

    def test_calendar_streaks_in_negative_zone_with_dst_and_leap(self):
        dates = [date(2024, 2, day) for day in range(25, 30)]
        dates += [date(2024, 3, day) for day in (9, 10)]
        try:
            with mock.patch.dict(os.environ, {"TZ": "America/New_York"}):
                time.tzset()
                now = int(datetime(2024, 3, 11, 0, 2).timestamp() * 1000)
                rows = [self.v2_row(id=str(d), time_created=int(datetime(d.year, d.month, d.day, 0, 2)
                        .timestamp() * 1000)) for d in dates]
                r = collect.build_record(db_path=self.v2_db(sessions=rows), now_ms=now)
                self.assertEqual([row["date"] for row in r["daily"]], [d.isoformat() for d in dates])
                self.assertEqual(r["stats"]["bestStreak"], 5)
                self.assertEqual(r["stats"]["currentStreak"], 2)
                self.assertEqual(r["coverage"]["offsetMinutes"], -240)
        finally:
            time.tzset()


if __name__ == "__main__":
    unittest.main()
