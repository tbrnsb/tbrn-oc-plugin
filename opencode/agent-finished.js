"use strict";

const { spawn } = require("node:child_process");
const { homedir } = require("node:os");
const { join } = require("node:path");

const script = join(homedir(), ".local", "bin", "agent-finished-notify.py");
const outcomes = new Map([
  ["session.execution.succeeded", "finished"],
  ["session.execution.failed", "failed"],
  ["session.idle", "finished"],
]);

module.exports = {
  id: "agent-finished",
  setup(ctx) {
    if (process.env.AGENT_NOTIFY === "0" || typeof ctx?.event?.subscribe !== "function") return;
    const controller = new AbortController();
    void (async () => {
      try {
        for await (const event of ctx.event.subscribe({ signal: controller.signal })) {
          if (controller.signal.aborted) break;
          const outcome = outcomes.get(event?.type);
          const data = event?.properties || event?.data || {};
          const id = data.sessionID || event?.sessionID;
          if (!outcome || typeof id !== "string" || !/^[a-zA-Z0-9_-]{1,160}$/.test(id))
            continue;
          const child = spawn("/usr/bin/python3", [script, id, outcome], { stdio: "ignore" });
          child.on("error", () => {});
          child.unref();
        }
      } catch {
        // Unsupported event streams and teardown are safe no-ops.
      }
    })();
    return () => controller.abort();
  },
};
