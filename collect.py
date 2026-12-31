#!/usr/bin/env python3
"""Read aggregate OpenCode usage from one SQLite snapshot. Emit one JSON record."""

import argparse
import difflib
import json
import os
import re
import selectors
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "opencode/opencode.db"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "tbrn.oc-plugin"
CACHE_VERSION = 4
SQL_SECONDS = 18
CLI_SECONDS = 3
MAX_BYTES = 2 * 1024 * 1024
# A single assistant message can include several MiB of tool output.
# Keep this budget separate from the small CLI and aggregate-cache limits.
MAX_TOOL_BYTES = 8 * 1024 * 1024
MAX_INT = 2**53 - 1
MAX_ROWS = 64
TOKEN_KEYS = ("input", "output", "reasoning", "cache_read", "cache_write")
KNOWN_NAMES = {
    "tools": {"bash", "shell", "read", "write", "edit", "patch", "apply_patch", "grep",
              "glob", "list", "task", "question", "todowrite", "webfetch", "websearch",
              "skill", "lsp", "codesearch", "multiedit"},
    "agents": {"build", "plan", "general", "explore", "compaction", "title", "summary"},
}
REQUIRED = {"id", "parent_id", "time_created", "tokens_input", "tokens_output"}
SAFE_LABEL = re.compile(r"[\w.+:-][\w.+:-]{0,119}", re.ASCII)
SCHEMAS = (("v2", "session_v2", "session_message"), ("legacy", "session", "part"))


def numeric(value, money=False):
    if type(value) not in (int, float) or not 0 <= value <= MAX_INT:
        return None
    return value if money else int(value) if int(value) == value else None


def utc_stamp(now):
    return datetime.fromtimestamp(now / 1000, timezone.utc).isoformat()


def result(now, status="empty", reason=""):
    local = datetime.fromtimestamp(now / 1000).astimezone()
    return {
        "schemaVersion": 3,
        "status": status,
        "reason": reason,
        "attemptedAt": utc_stamp(now),
        "generatedAt": utc_stamp(now) if status == "empty" else None,
        "source": {"schema": None, "scope": "all", "cli": "disabled", "tools": False},
        "coverage": {"first": None, "last": None, "today": local.date().isoformat(),
                     "offsetMinutes": int(local.utcoffset().total_seconds() / 60),
                     "zone": local.tzname() or "", "complete": False, "undated": 0},
        "allTime": {"sessions": 0, "tokens": 0, "additions": None, "deletions": None,
                    "cost": None, "datedTokens": 0, "components": {}},
        "stats": {"bestStreak": 0, "currentStreak": 0, "activeDays": 0, "avgTokens": 0,
                  "sessions": 0, "subagents": 0, "prompts": None, "steps": None, "cost": None,
                  **{f"oc_{key}": None for key in ("sessions", "subagents", "tokens", "cost",
                                                    "prompts", "steps")}},
        **{key: [] for key in ("daily", "models", "agents", "subagents", "tools",
                              "dispatch", "providers", "projects")},
        "hours": [0] * 24,
    }


class StoreError(Exception):
    pass


class Labels:
    """Keep arbitrary configuration names (paths, commands, titles) out by default."""

    def __init__(self, detail):
        self.detail = detail
        self.names = defaultdict(dict)

    def get(self, group, raw):
        if not isinstance(raw, str) or not raw or len(raw) > 120:
            return "?"
        if raw in KNOWN_NAMES.get(group, ()) or (self.detail and SAFE_LABEL.fullmatch(raw)):
            return raw
        names = self.names[group]
        if raw not in names and len(names) >= 2048:
            return "?"
        return names.setdefault(raw, f"{group.rstrip('s').title()} {len(names) + 1}")


def columns(conn, table):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def schema(conn):
    candidates = []
    for family, table, messages in SCHEMAS:
        cols = columns(conn, table)
        if not cols:
            continue
        populated = conn.execute(f"SELECT EXISTS(SELECT 1 FROM {table})").fetchone()[0]
        if populated and not REQUIRED <= cols:
            raise StoreError("db_schema")
        if REQUIRED <= cols:
            candidates.append((family, table, messages, cols, populated))
    if not candidates:
        raise StoreError("db_schema")
    choice = next((candidate for candidate in candidates if candidate[-1]), candidates[0])
    return choice, {c[0]: c[-1] for c in candidates}


def fingerprint(path):
    parts = []
    for p in (path, Path(f"{path}-wal"), Path(f"{path}-journal")):
        try:
            stat = p.stat()
            parts.append([stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns])
        except FileNotFoundError:
            parts.append(None)
    return parts


def cache_read(name):
    try:
        with (Path(CACHE_DIR) / name).open() as file:
            raw = file.read(MAX_BYTES + 1)
            value = json.loads(raw) if len(raw) <= MAX_BYTES else None
            if isinstance(value, dict) and value.get("version") == CACHE_VERSION:
                return value
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def cache_write(name, obj):
    tmp = None
    try:
        path = Path(CACHE_DIR)
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=path, delete=False) as file:
            tmp = file.name
            json.dump({"version": CACHE_VERSION, **obj}, file, allow_nan=False)
        os.replace(tmp, path / name)
    except OSError:
        pass
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def cli_stats(value):
    if not isinstance(value, dict):
        return {}
    data = {key: n for key in ("sessions", "subagents", "prompts", "steps", "cost")
            if (n := numeric(value.get(key), key == "cost")) is not None}
    src = value.get("tokens")
    if isinstance(src, dict):
        cache = src.get("cache") if isinstance(src.get("cache"), dict) else {}
        parts = {key: numeric(src.get(key)) for key in ("input", "output", "reasoning")}
        parts["cache"] = {key: numeric(cache.get(key)) for key in ("read", "write")}
        if any(n is not None for n in (parts["input"], parts["output"], parts["reasoning"],
                                       parts["cache"]["read"], parts["cache"]["write"])):
            data["tokens"] = parts
    return data


def fetch_cli():
    """Limit bytes and time. Discard stderr and kill the whole CLI group on exit."""
    try:
        proc = subprocess.Popen(["opencode", "stats", "--json"], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    except FileNotFoundError:
        return {}, "cli_missing"
    except OSError:
        return {}, "cli_failed"
    deadline = time.monotonic() + CLI_SECONDS
    payload = bytearray()
    try:
        with selectors.DefaultSelector() as poll:
            poll.register(proc.stdout, selectors.EVENT_READ)
            while time.monotonic() < deadline and poll.select(max(0, deadline - time.monotonic())):
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    break
                payload.extend(chunk)
                if len(payload) > MAX_BYTES:
                    return {}, "cli_invalid"
            else:
                return {}, "cli_timeout"
        if proc.wait(timeout=max(0, deadline - time.monotonic())):
            return {}, "cli_failed"
        value = cli_stats(json.loads(payload))
        return (value, "") if value else ({}, "cli_invalid")
    except subprocess.TimeoutExpired:
        return {}, "cli_timeout"
    except (ValueError, RecursionError, OSError):
        return {}, "cli_invalid"
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.stdout.close()
        proc.wait()


def get_cli(revision, fresh):
    cached = {} if fresh else cache_read("stats-v4.json")
    age = time.time() - (numeric(cached.get("saved"), True) or 0)
    if cached.get("revision") == revision and 0 <= age < 300:
        value = cli_stats(cached.get("value"))
        if value:
            return value, "cached"
    value, reason = fetch_cli()
    if value:
        cache_write("stats-v4.json", {"value": value, "revision": revision, "saved": time.time()})
    return value, reason or "available"


def line_delta(name, item):
    state = item.get("state")
    if not isinstance(state, dict) or state.get("status") != "completed":
        return None
    args = state.get("input")
    if not isinstance(args, dict):
        return None
    if name == "write":
        content = args.get("content")
        if isinstance(content, str):
            # A new file adds its content. Overwrites have unknown old content.
            return (len(content.splitlines()), 0)
    if name == "edit":
        old, new = args.get("oldString"), args.get("newString")
        if isinstance(old, str) and isinstance(new, str) and len(old) + len(new) <= 65536:
            a, b = old.splitlines(), new.splitlines()
            if len(a) * len(b) <= 250000:
                edits = difflib.SequenceMatcher(None, a, b).get_opcodes()
                return (sum(end - start for op, _, _, start, end in edits if op in ("insert", "replace")),
                        sum(end - start for op, start, end, _, _ in edits if op in ("delete", "replace")))
    if name in ("patch", "apply_patch"):
        patch = args.get("patchText") or args.get("patch")
        if isinstance(patch, str):
            lines = patch.splitlines()
            return (sum(s.startswith("+") and not s.startswith("+++") for s in lines),
                    sum(s.startswith("-") and not s.startswith("---") for s in lines))
    return None


def ranking(counter, metric):
    return [{"name": name, metric: value} for name, value in
            sorted(counter.items(), key=lambda pair: (-pair[1], pair[0]))[:MAX_ROWS]]


def tool_usage(conn, family, messages, session, where, params, names, revision):
    def missing():
        return {"tools": [], "toolsComplete": False, "calls": None, "changes": None,
                "prompts": None}
    required = {"session_id", "data"} | ({"type"} if family == "v2" else set())
    if not required <= columns(conn, messages):
        return missing()
    cached = cache_read("tools-v4.json") if revision else {}
    value = cached.get("value")
    if (revision and cached.get("revision") == revision and isinstance(value, dict)
            and isinstance(value.get("tools"), list)
            and len(value["tools"]) <= MAX_ROWS and all(
                isinstance(row, dict) and isinstance(row.get("name"), str)
                and len(row["name"]) <= 120 and numeric(row.get("calls")) is not None
                for row in value["tools"])
            and isinstance(value.get("toolsComplete"), bool)
            and all(key in value and (value[key] is None or numeric(value[key]) is not None)
                    for key in ("calls", "prompts"))
            and "changes" in value and (value["changes"] is None or (
                isinstance(value["changes"], list) and len(value["changes"]) == 2
                and all(numeric(n) is not None for n in value["changes"])))):
        return value

    join = f"AND m.session_id IN (SELECT s.id FROM {session} s WHERE 1=1 {where})"
    kind = "AND m.type = 'assistant'" if family == "v2" else ""
    data_column = f"CASE WHEN length(CAST(m.data AS BLOB)) <= {MAX_TOOL_BYTES} THEN m.data END"
    rows = conn.execute(
        f"SELECT {data_column} FROM {messages} m WHERE "
        f"(length(CAST(m.data AS BLOB)) > {MAX_TOOL_BYTES} OR m.data LIKE '%\"tool\"%') {kind} {join}",
        params,
    )
    counts = Counter()
    added = deleted = 0
    complete = True
    known_changes = False
    for (raw,) in rows:
        try:
            obj = json.loads(raw)
        except (TypeError, ValueError, RecursionError):
            complete = False
            continue
        items = obj.get("content") if family == "v2" and isinstance(obj, dict) else [obj]
        if not isinstance(items, list):
            complete = False
            continue
        for item in items:
            if not isinstance(item, dict) or item.get("type") != "tool":
                continue
            raw_name = item.get("name" if family == "v2" else "tool")
            name = names.get("tools", raw_name)
            counts[name] += 1
            delta = line_delta(raw_name, item)
            if delta is not None:
                a, d = delta
                known_changes = True
                added += a
                deleted += d
    prompts = None
    if family == "v2":
        prompts = conn.execute(
            f"SELECT count(*) FROM {messages} m WHERE m.type = 'user' {join}", params).fetchone()[0]
    return {"tools": ranking(counts, "calls"), "toolsComplete": complete,
            "calls": sum(counts.values()), "prompts": prompts,
            "changes": [added, deleted] if known_changes and complete else None}


def streaks(dates, today):
    end = previous = None
    best = run = 0
    for day in sorted(dates):
        run = run + 1 if previous and (day - previous).days == 1 else 1
        best = max(best, run)
        end = previous = day
    return best, run if end and (today - end).days <= 1 else 0


def parse_model(raw):
    try:
        obj = json.loads(raw) if isinstance(raw, str) and len(raw) <= 4096 else None
    except (ValueError, RecursionError):
        obj = None
    if isinstance(obj, dict):
        return obj.get("providerID"), obj.get("id")
    return None, None


def aggregate(conn, record, project, show_names, revision):
    (family, table, message_table, cols, _), families = schema(conn)
    source, all_time, stats, coverage = (record[k] for k in ("source", "allTime", "stats", "coverage"))
    source.update(schema=family, scope="project" if project else "all")
    if project and "project_id" not in cols:
        raise StoreError("db_schema")
    where = " AND s.project_id = ?" if project else ""
    params = (project,) if project else ()
    # v2 is authoritative. If older IDs are not in it, metrics are a lower bound.
    migration_gap = family == "v2" and families.get("legacy") and conn.execute(
        "SELECT EXISTS(SELECT 1 FROM session l WHERE l.id NOT IN "
        "(SELECT id FROM session_v2 WHERE id IS NOT NULL))").fetchone()[0]

    def column(name):
        return f"s.{name}" if name in cols else "NULL"

    names = Labels(show_names)
    dates, models = {}, {}
    providers, agents, children, dispatch = (Counter() for _ in range(4))
    totals, present = Counter(), set()
    today = date.fromisoformat(coverage["today"])
    rows = conn.execute(
        f"SELECT s.time_created, s.parent_id, {column('agent')}, "
        f"{'p.agent' if 'agent' in cols else 'NULL'}, {column('model')}, {column('cost')}, "
        f"{column('summary_additions')}, {column('summary_deletions')}, "
        f"{', '.join(column('tokens_' + key) for key in TOKEN_KEYS)} FROM {table} s "
        f"LEFT JOIN {table} p ON p.id = s.parent_id WHERE 1=1 {where}", params)
    for created, parent, agent, parent_agent, model, cost, added, removed, *parts in rows:
        all_time["sessions"] += 1
        tok = 0
        for key, raw in zip(TOKEN_KEYS, parts):
            n = numeric(raw)
            if n is not None:
                present.add(key)
                totals[key] += n
                tok += n
        all_time["tokens"] += tok
        for key, raw in (("cost", cost), ("additions", added), ("deletions", removed)):
            n = numeric(raw, key == "cost")
            if n is not None:
                all_time[key] = (all_time[key] or 0) + n
        try:
            start = datetime.fromtimestamp(created / 1000) if numeric(created) and created > 0 else None
        except (OverflowError, OSError, ValueError):
            start = None
        if start and start.date() <= today:
            bucket = dates.setdefault(start.date(), {"date": start.date().isoformat(),
                                                      "tokens": 0, "sessions": 0})
            bucket["tokens"] += tok
            bucket["sessions"] += 1
            record["hours"][start.hour] += 1
            all_time["datedTokens"] += tok
        else:
            coverage["undated"] += 1

        provider, model_id = parse_model(model)
        provider_label = names.get("providers", provider)
        model_label = names.get("models", model_id)
        model_row = models.setdefault((provider_label, model_label), {
            "provider": provider_label, "id": model_label, "name": model_label, "sessions": 0, "tokens": 0})
        model_row["sessions"] += 1
        model_row["tokens"] += tok
        providers[provider_label] += 1
        agent_label = names.get("agents", agent)
        if parent:
            stats["subagents"] += 1
            children[agent_label] += 1
            dispatch[names.get("agents", parent_agent), agent_label] += 1
        else:
            agents[agent_label] += 1

    if not all_time["sessions"]:
        coverage["complete"] = not migration_gap
        if migration_gap:
            record.update(status="partial", reason="migration_gap")
        return None
    coverage.update(first=min(dates).isoformat() if dates else None,
                    last=max(dates).isoformat() if dates else None,
                    complete=not migration_gap and not coverage["undated"])
    stats["bestStreak"], stats["currentStreak"] = streaks(dates, today)
    stats.update(sessions=all_time["sessions"], activeDays=len(dates),
                 avgTokens=round(all_time["datedTokens"] / len(dates)) if dates else 0,
                 cost=round(all_time["cost"], 6) if all_time["cost"] is not None else None)
    all_time["cost"] = stats["cost"]
    all_time["components"] = {key: totals[key] if key in present else None for key in TOKEN_KEYS}
    record.update(daily=[dates[d] for d in sorted(dates)], providers=ranking(providers, "sessions"),
                  agents=ranking(agents, "sessions"), subagents=ranking(children, "sessions"),
                  models=sorted(models.values(), key=lambda m: (-m["tokens"], m["name"]))[:MAX_ROWS],
                  dispatch=[{"from": a, "to": b, "count": n}
                            for (a, b), n in dispatch.most_common(MAX_ROWS)])
    try:
        tools = tool_usage(conn, family, message_table, table, where, params, names, revision)
    except sqlite3.Error as error:
        if (getattr(error, "sqlite_errorcode", 0) & 255) != sqlite3.SQLITE_INTERRUPT:
            raise
        tools = None
    source.update(tools=bool(tools and tools["toolsComplete"]), calls=tools["calls"] if tools else None)
    record["tools"] = tools["tools"] if tools else []
    stats["prompts"] = tools["prompts"] if tools else None
    if family == "v2" and not (all_time["additions"] or all_time["deletions"]):
        changes = tools["changes"] if tools else None
        all_time["additions"], all_time["deletions"] = changes or (None, None)
        source["lines"] = "tools" if changes else None
    else:
        source["lines"] = "session" if all_time["additions"] is not None else None
    reason = ("migration_gap" if migration_gap else "undated_sessions" if coverage["undated"]
              else "tool_timeout" if tools is None
              else "tool_data" if not tools["toolsComplete"] else "")
    record.update(status="partial" if reason else "ready", reason=reason)
    return tools


def build_record(db_path=None, now_ms=None, project_id=None, *, show_names=False, use_cli=False,
                 fresh=False):
    path = Path(db_path or DB_PATH).absolute()
    now = now_ms if now_ms is not None else time.time() * 1000
    project = project_id if project_id and project_id != "all" else None
    record = result(now)
    try:
        first = fingerprint(path)
        if not first[0]:
            return result(now, "unavailable", "db_missing")
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.35)
        try:
            expiry = time.monotonic() + SQL_SECONDS
            conn.set_progress_handler(lambda: time.monotonic() > expiry, 2000)
            conn.execute("BEGIN")
            conn.execute("PRAGMA trusted_schema = OFF")
            cache_key = [first, CACHE_VERSION, MAX_TOOL_BYTES] if not project and not show_names else None
            tools = aggregate(conn, record, project, show_names, cache_key)
            if tools is not None and cache_key and fingerprint(path) == first:
                cache_write("tools-v4.json", {"value": tools, "revision": cache_key})
        finally:
            conn.close()
        if use_cli and not project and db_path is None and record["allTime"]["sessions"]:
            value, state = get_cli(first, fresh)
            record["source"]["cli"] = state
            for key, n in value.items():
                record["stats"]["oc_" + key] = n
            if not value and record["status"] == "ready":
                record.update(status="partial", reason=state)
        return record
    except StoreError as error:
        return result(now, "error", str(error))
    except sqlite3.Error as error:
        code = getattr(error, "sqlite_errorcode", 0) & 255
        reason = {sqlite3.SQLITE_BUSY: "db_busy", sqlite3.SQLITE_LOCKED: "db_busy",
                  sqlite3.SQLITE_NOTADB: "db_corrupt", sqlite3.SQLITE_CORRUPT: "db_corrupt",
                  sqlite3.SQLITE_INTERRUPT: "timeout", sqlite3.SQLITE_CANTOPEN: "db_access"}.get(code, "db_read")
        return result(now, "error", reason)
    except OSError:
        return result(now, "error", "db_access")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", default="all")
    parser.add_argument("--names", action="store_true")
    parser.add_argument("--cli", action="store_true")
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()
    # Quickshell stops the process on unload. Unwind as well so an optional CLI
    # process group is reaped rather than surviving the collector.
    def terminate(_signum, _frame):
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, terminate)
    try:
        record = build_record(project_id=args.project, show_names=args.names,
                              use_cli=args.cli, fresh=args.fresh)
        output = json.dumps(record, allow_nan=False, separators=(",", ":"))
    except Exception:
        output = json.dumps(result(time.time() * 1000, "error", "collector_failed"))
    sys.stdout.write(output + "\n")


if __name__ == "__main__":
    main()
