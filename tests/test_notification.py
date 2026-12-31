"""Exercise the opt-in helper with fixture data and an intercepted notifier."""

import importlib.util
import os
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MODULE = Path(__file__).resolve().parents[1] / "opencode" / "agent-finished-notify.py"
spec = importlib.util.spec_from_file_location("agent_finished", MODULE)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


class Toasts(unittest.TestCase):
    now = 1792699000000

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / "cache"
        (self.root / "opencode").mkdir()
        self.db = self.root / "opencode/opencode.db"
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE session_v2 (id TEXT PRIMARY KEY, parent_id TEXT, time_updated INT, "
                       "time_created INT, tokens_input INT, tokens_reasoning INT, agent TEXT)")
            db.executemany("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?)", [
                ("private-child-id", "private-parent-id", self.now, self.now - 50000, 190, 100, "<unsafe>"),
                ("private-parent-id", None, self.now, self.now - 55000, 40, 10, "hush")])
        self.addCleanup(mock.patch.stopall)
        mock.patch.multiple(hook, DATA=self.root, CACHE=self.cache).start()
        self.send = mock.patch.object(hook.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)).start()
        mock.patch.dict(os.environ, {"AGENT_NOTIFY_ALL": "0", "AGENT_NOTIFY_DETAILS": "0"}).start()

    def test_default_no_private_detail_and_dedupe(self):
        hook.notify("private-child-id", "finished", self.now)
        hook.notify("private-child-id", "failed", self.now)
        hook.notify("private-parent-id", "finished", self.now)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(self.send.call_args.args[0][-1], "Subagent finished.")
        state = (self.cache / hook.STATE_NAME).read_text()
        self.assertNotIn("private-", state)
        self.assertNotIn("unsafe", state)

    def test_opted_in_details_excludes_name(self):
        with mock.patch.dict(os.environ, {"AGENT_NOTIFY_ALL": "1", "AGENT_NOTIFY_DETAILS": "1"}):
            hook.notify("private-parent-id", "failed", self.now)
        self.assertEqual(self.send.call_args.args[0][-1], "Session failed. 0m 55s · 50 tokens")

    def test_missing_notifier_leaves_event_retryable(self):
        self.send.side_effect = FileNotFoundError
        with self.assertRaises(FileNotFoundError):
            hook.notify("private-child-id", "finished", self.now)
        self.assertEqual((self.cache / hook.STATE_NAME).read_text(), "{}")
        self.send.side_effect = None
        hook.notify("private-child-id", "finished", self.now)

    def test_expired_and_unsupported_are_quiet(self):
        hook.notify("private-child-id", "finished", self.now + hook.WINDOW_MS + 1)
        self.db.unlink()
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE session_v2 (id TEXT)")
        hook.notify("private-child-id", "finished", self.now)
        self.send.assert_not_called()
