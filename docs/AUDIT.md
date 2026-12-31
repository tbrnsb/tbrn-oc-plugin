# TBRN OpenCode verification

## Design and behavior

The panel keeps the robot and the three original destinations, now named Activity, Agents and Totals. The bar uses the host foreground and draws the robot without an icon font. The popup uses Omarchy’s keyboard panel and theme roles for its surface, fonts, position and motion.

| Surface | Findings addressed | Verification |
| --- | --- | --- |
| Bar and popup | A hard-coded icon and palette behaved poorly on light and transparent bars. Opening the popup forced a reread. | The robot follows the bar foreground. Opening a fresh result uses the existing reading. |
| Activity | The old year and all-time views projected a fixed span. The 28-day chart and lifetime totals could use different denominators. | The four charts and the Activity headline use the same dates. Calendar tests cover DST, leap day, empty buckets and history past 600 days. |
| Agents | The dispatch graph could imply a parent identity the database did not record. Dense bars depended on small hover targets. | Handoffs use readable parent-to-child rows and mark an unknown parent. The hourly chart has keyboard inspection and a values list. |
| Totals | CLI numbers could overwrite local counts and hide missing data. Model and tool names could leave the process as raw strings. | Sectioned local and optional CLI counts. Unavailable fields keep their own state. Custom labels use aliases by default. Names in opt-in mode must be bounded identifiers. |
| Disclosures and help | A single disclosure switch opened unrelated sections. Tab was intercepted as panel navigation. | Each list opens independently. Native focus moves through the fixed header and body; Enter and Space activate the focused control. |
| Loading and recovery | Missing, corrupt, empty and busy histories looked the same. An optional CLI failure could erase valid data. | Typed DB outcomes and safe recovery messages. A genuine empty store clears old results. Refresh failures retain the last successful reading with its timestamp. |
| Optional toasts | Agent names appeared in notification bodies. Read failures and concurrent writes could expose details or duplicate events. | Generic completion text by default, locked deduplication, optional elapsed time and tokens, no stderr from the hook. |

## Collection contract

The collector emits one JSON object. Schema 3 adds `status`, `reason`, `attemptedAt`, `source` and `coverage` to the version 2 field set. `generatedAt` is the successful snapshot time, or null when collection fails. `projects` is an empty compatibility field. `stats.oc_*` contain only optional CLI totals.

A read transaction keeps session, agent and tool queries on the same snapshot. The session table must supply an ID, parent ID, creation time and input and output token columns. Available auxiliary columns and message tables supply the other metrics. The newer populated table wins when both formats exist. The collector marks partial coverage when legacy-only IDs remain and avoids mixing overlapping records.

The tool cache keys its aggregate to the database, WAL and journal identity and change timestamps. Inserts, updates, deletes and replacements require a new scan. If the source changes during collection, the collector skips writing that result to cache. The cache keeps no underlying prompts, paths or private names. Scope-specific and name-bearing tool queries skip this cache. Each message is limited to 8 MiB before parsing. A 3 MiB regression fixture confirms that the collector counts the call without copying its output into the cache. SQLite has a 350 ms busy timeout and an 18 s query budget. The optional CLI has a 3 s timeout and a bounded output buffer. The QML runner adds a 24 s deadline.

## Checks

- Omarchy 4.6.1-1 and Qt 6.12.1. Run `omarchy plugin validate "$PWD"` and `qmllint -I <import-root> --max-warnings 0 Main.qml Panel.qml`, with `<import-root>/qs` pointing to the installed Omarchy shell directory.
- In nested Hyprland with synthetic history, the two appearances rendered Activity, Agents, Totals, help, missing data and an empty store. The light session also demonstrated stale results after a fresh read failed. The second capture round confirmed aligned metrics and no plugin scene errors.
- Dark and light fixture captures measured text contrast of 18.76:1 and 18.16:1, and chart bars of 8.03:1 and 6.24:1. A final pass increased the contrast of idle control outlines and zero markers.
- 34 Python cases plus five chart/date cases passed from a clean package. The Python tests create their own databases and replace OpenCode and notification commands with fixtures.
- A 196 MiB synthetic store with 160 sessions and 50,320 message rows returned identical 50,480 tool calls on cold and warm runs. The measured wall times were 1.73 s cold and 0.14 s warm, with 0.98 s and 0.10 s user CPU. The combined high-water memory measurement was about 29 MiB.
- OpenCode stores with no supported table are reported as incompatible. The collector treats incomplete data as a lower bound. Values for days without records can be unknown in that case.

## Marketplace

The existing listing is Developer Tools / AI and belongs to `tbrnsb/tbrn-oc-plugin`. The listing’s prior approval applies to the reviewed snapshot. The manifest keeps `tbrn.oc-plugin`, the root widget entry point, schema 1, on-demand activation, and one slot. The package includes its MIT license and root preview. See the [listing approval](https://github.com/omacom/omarchy-plugin-marketplace/issues/13387), [build guide](https://plugins.omarchy.org/publish.html), [submission guide](https://github.com/omacom/omarchy-plugin-marketplace/blob/main/SUBMISSION.md), and [snapshot verification guide](https://github.com/omacom/omarchy-plugin-marketplace/blob/main/VERIFICATION.md).
