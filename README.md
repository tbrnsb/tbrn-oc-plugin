# TBRN OpenCode

See what OpenCode did from the Omarchy bar. Click the robot to check recent token use, see which agents handed off work, or look up lifetime totals.

<p>
  <img src="preview.png" alt="Activity with a seven-day token chart, dated sessions and model totals" width="258">
  <img src="assets/screenshot2.png" alt="Agents with peak hours, lead session counts and handoffs" width="258">
  <img src="assets/screenshot3.png" alt="Totals in the light theme with token components, cost and tool calls" width="258">
</p>

Screenshots use synthetic history. [Activity in the light theme](assets/screenshot.png).

## Install

Use Omarchy 4.6 with Python 3 and a local OpenCode SQLite history. The panel works with the `session_v2` store and older `session` stores that expose usage columns.

```sh
omarchy plugin add https://github.com/tbrnsb/tbrn-oc-plugin.git
omarchy plugin enable tbrn.oc-plugin --section right
```

Click the robot. If you just installed OpenCode, start a session, then select **Refresh**. To upgrade an existing installation, run `omarchy plugin update tbrn.oc-plugin`. The plugin keeps its original ID and refresh interval setting.

## Read the panel

| Tab | What you can see |
| --- | --- |
| **Activity** | Token history, dated sessions and active days for 7 days, 28 days, 52 weeks or all time. Current and best streaks and model totals cover the full history. |
| **Agents** | Local session start hours, lead agents, subagents and parent-to-child handoffs. |
| **Totals** | Lifetime sessions, token components, recorded cost, available line counts, tool calls and providers. |

Activity uses local calendar dates. Each short range includes today. All time starts on the first dated session and uses daily, monthly or yearly buckets as history grows. Sessions with missing dates contribute to Totals. A streak still counts when yesterday was active and today has no session yet.

Focus a chart and use **←** or **→** to inspect each value, or select **Show chart values** for a list. The current time bucket shows activity so far. Rankings show up to 64 entries and keep the full recorded denominator.

| Control | Action |
| --- | --- |
| Click the robot | Open or close |
| **1**, **2**, **3** | Activity, Agents, Totals |
| **←** / **→** | Switch tabs or move within a focused range selector or chart |
| **Tab** / **Shift+Tab** | Move focus |
| **Space** / **Enter** | Activate the focused control |
| **↑** / **↓**, **PgUp** / **PgDn** | Scroll |
| **Home** / **End** | Jump to the beginning or end |
| **R** | Refresh |
| **F1** or **Keys** | Keyboard shortcuts and **Open terminal** |
| **Esc** | Close help or the panel |
| Right-click the robot | Open a terminal |

External launchers can call `omarchy-shell tbrn.oc-plugin open`. The same target accepts `close`, `toggle`, `show`, `hide`, `refresh`, `next` and `status`. Status reports readiness, the selected tab and range, and the age of the last reading.

## Settings

Set per-widget options with Omarchy. Use `--json` for numbers and booleans. Omarchy stores the values on the widget’s bar entry in `~/.config/omarchy/shell.json`.

```sh
omarchy bar set tbrn.oc-plugin defaultRange 28d
omarchy bar set tbrn.oc-plugin refreshIntervalSec 600 --json
```

| Setting | Default | Effect |
| --- | --- | --- |
| `defaultRange` | `7d` | Choose `7d`, `28d`, `52w` or `all`. |
| `openTab` | `last` | Reopen the last tab, or choose `activity`, `agents` or `totals`. |
| `autoRefresh` | `true` | Poll while the panel is open or while today’s count appears on the bar. |
| `refreshIntervalSec` | `900` | Set 30–3600 seconds in 30-second steps. |
| `showToday` | `false` | Show today’s token count on a horizontal bar when dated coverage is complete. |
| `showNames` | `false` | Show local model, provider, agent and tool names when they are plain identifiers. |
| `useCli` | `false` | Run `opencode stats --json` and display its totals separately. The command must be on the shell’s PATH. |

## Where the numbers come from

`Main.qml` runs one bounded collector at a time. `collect.py` opens `${XDG_DATA_HOME:-$HOME/.local/share}/opencode/opencode.db` read-only. It uses one SQLite snapshot for related counts and prefers the populated newer tables. If older records remain outside the new store, the panel reports partial coverage.

Token totals sum the recorded input, output, reasoning, cache read and cache write columns. OpenCode’s recorded cost is informational and may differ from a bill. Where session line totals are absent, the widget can estimate changes from completed edit, write and patch calls. These estimates count operations, including overwrites. A missing value appears as **Unavailable**. Messages larger than 8 MiB are skipped before parsing. The panel flags incomplete tool counts and keeps session totals available.

The optional OpenCode command can count a different scope. Its totals appear in a separate section. The widget refreshes that command’s five-minute cache when you select **Refresh**. If a database refresh fails, the panel keeps the last successful reading in memory and marks it stale.

The default view uses numbered aliases for custom names. The collector skips project paths, titles and prompt text in its output. It writes aggregate tool and optional command caches under `${XDG_CACHE_HOME:-$HOME/.cache}/tbrn.oc-plugin/`. Refresh after deleting `tools-v4.json` or `stats-v4.json` there to rebuild that cache. Older plugin versions may have left `tools.json` or `opencode_stats.json` in the same folder.

## Optional agent notifications

The separate OpenCode hook sends a normal desktop notification when a subagent finishes or fails. Omarchy respects its current notification-silencing setting. To install the hook, run these commands from the repository with Python and `notify-send` available. Review both destination filenames first if you have other OpenCode hooks.

```sh
hook_dir="${XDG_CONFIG_HOME:-$HOME/.config}/opencode/plugins"
mkdir -p "$hook_dir" "$HOME/.local/bin"
cp -n opencode/agent-finished.js "$hook_dir/"
cp -n opencode/agent-finished-notify.py "$HOME/.local/bin/"
```

Restart OpenCode. Set `AGENT_NOTIFY_ALL=1` in the OpenCode environment to include lead sessions, or `AGENT_NOTIFY_DETAILS=1` to add elapsed time and token count. Use `AGENT_NOTIFY=0` to silence the hook. To remove it, delete the copies you installed after checking whether you edited them, then restart OpenCode. Its local deduplication files are `notified-v2.json` and `notified-v2.lock` in the plugin cache. An older hook may have left `notified.json` there.

## Remove

```sh
omarchy plugin disable tbrn.oc-plugin
omarchy plugin remove tbrn.oc-plugin
```

Omarchy removes the bar entry and plugin checkout. You can clear the plugin’s cache files separately. If you added an external shortcut or installed the optional OpenCode hook, remove those in their own configuration.

## Development

```sh
python3 -B -m unittest discover -s tests
node --test tests/test_activity.js
omarchy plugin validate "$PWD"
```

The tests use temporary SQLite stores, a fake OpenCode command and a fake notification helper. Node.js is only needed for the chart tests. See the [verification notes](docs/AUDIT.md) for tested versions and coverage.

[MIT license](LICENSE)
