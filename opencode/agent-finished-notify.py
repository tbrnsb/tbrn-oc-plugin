#!/usr/bin/env python3
"""Optional, local OpenCode completion notifications."""

import fcntl
from contextlib import closing
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "tbrn.oc-plugin"
WINDOW_MS = 10 * 60 * 1000
STATE_NAME = "notified-v2.json"
LOCK_NAME = "notified-v2.lock"


def session(id_):
    path = DATA / "opencode/opencode.db"
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=.2)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        for table in ("session_v2", "session"):
            cols = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
            if not {"id", "parent_id", "time_updated"} <= cols:
                continue
            created = "time_created" if "time_created" in cols else "NULL"
            tokens = " + ".join(
                f"COALESCE({col}, 0)" for col in ("tokens_input", "tokens_output",
                    "tokens_reasoning", "tokens_cache_read", "tokens_cache_write")
                if col in cols) or "0"
            row = db.execute(f"SELECT parent_id, time_updated, {created}, {tokens} "
                             f"FROM {table} WHERE id = ?", (id_,)).fetchone()
            if row:
                return row
    return None


def detail(created, updated, tokens):
    duration = max(0, round((updated - created) / 1000)) if type(created) is int else 0
    pieces = [f"{duration // 60}m {duration % 60}s"] if duration else []
    if type(tokens) is int and tokens > 0:
        pieces.append(f"{tokens:,} tokens")
    return " · ".join(pieces)


def load_state(path, now):
    try:
        with path.open() as file:
            raw = file.read(262145)
        value = json.loads(raw) if len(raw) <= 262144 else {}
        if isinstance(value, dict):
            return {key: stamp for key, stamp in value.items()
                    if len(key) == 64 and type(stamp) is int and 0 <= now - stamp <= WINDOW_MS}
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def save_state(path, state):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
            tmp = file.name
            ordered = sorted(state.items(), key=lambda row: row[1], reverse=True)
            json.dump(dict(ordered[:1000]), file, separators=(",", ":"))
        os.replace(tmp, path)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def notify(id_, outcome, now):
    row = session(id_)
    if not row:
        return
    parent, updated, created, tokens = row
    if type(updated) is not int or not 0 <= now - updated <= WINDOW_MS:
        return
    if not parent and os.environ.get("AGENT_NOTIFY_ALL") != "1":
        return
    kind = "Subagent" if parent else "Session"
    message = f"{kind} {outcome}."
    if os.environ.get("AGENT_NOTIFY_DETAILS") == "1" and (summary := detail(created, updated, tokens)):
        message += " " + summary
    key = hashlib.sha256(id_.encode()).hexdigest()
    CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = CACHE / STATE_NAME
    with lock_state():
        state = load_state(path, now)
        if state.get(key) == updated:
            return
        state[key] = updated
        save_state(path, state)

    sent = False
    try:
        result = subprocess.run(["notify-send", "--app-name=OpenCode", "--urgency=normal",
                                 "--", "OpenCode", message], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
        sent = result.returncode == 0
    finally:
        if not sent:
            with lock_state():
                state = load_state(path, now)
                if state.get(key) == updated:
                    del state[key]
                    save_state(path, state)


def lock_state():
    lock = os.fdopen(os.open(CACHE / LOCK_NAME, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
    except OSError:
        lock.close()
        raise
    return lock



def main():
    if os.environ.get("AGENT_NOTIFY") == "0" or not 2 <= len(sys.argv) <= 3:
        return
    id_ = sys.argv[1]
    outcome = sys.argv[2] if len(sys.argv) == 3 else "finished"
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", id_) or outcome not in ("finished", "failed"):
        return
    try:
        notify(id_, outcome, int(time.time() * 1000))
    except (OSError, sqlite3.Error, subprocess.SubprocessError, ValueError):
        # Notifications are a convenience. Keep filesystem and DB errors private.
        pass


if __name__ == "__main__":
    main()
