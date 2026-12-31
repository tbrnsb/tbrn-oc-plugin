"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");

process.env.TZ = "America/New_York";
const context = vm.createContext({});
const source = fs.readFileSync(path.join(__dirname, "..", "Activity.js"), "utf8");
vm.runInContext(source.replace(/^.pragma library/, ""), context);

const { key, parseDate, series, step, validDate } = context;
const start = parseDate("2023-08-01");
const today = "2025-04-20";
const rows = [];
for (let day = start, index = 0; key(day) <= today; day = step(day, 1), index++)
    if (index % 4 !== 0) rows.push({date: key(day), tokens: index, sessions: 1});
const coverage = {first: rows[0].date, complete: true};

test("shown token total and chart share exact date bounds across all four ranges", () => {
    for (const [range, width, count] of [[0, 7, 7], [1, 28, 4], [2, 364, 52], [3, 629, 21]]) {
        const view = series(rows, today, range, coverage);
        const first = range === 3 ? coverage.first : key(step(parseDate(today), 1 - width));
        const filtered = rows.filter(row => row.date >= first);
        assert.equal(key(view.first), first);
        assert.equal(view.samples.length, count);
        assert.equal(view.total, filtered.reduce((sum, row) => sum + row.tokens, 0));
        assert.equal(view.sessions, filtered.length);
        assert.equal(view.total, view.samples.reduce((sum, bin) => sum + bin.value, 0));
        assert.equal(view.samples.at(-1).complete, false);
    }
});

test("DST and leap days remain distinct calendar dates", () => {
    assert.equal(key(step(parseDate("2024-02-28"), 1)), "2024-02-29");
    assert.equal(key(step(parseDate("2024-03-10"), 1)), "2024-03-11");
    assert.equal(key(step(parseDate("2024-11-03"), -1)), "2024-11-02");
    assert.equal(validDate("2024-02-30"), false);
});

test("empty bins from incomplete sources remain unknown", () => {
    const view = series([{date:today, tokens:10, sessions:1}], today, 1, {complete:false});
    assert.deepEqual(Array.from(view.samples, x => x.unknown), [true, true, true, false]);
    assert.equal(view.total, 10);
});

test("long history collapses to calendar years without truncating dates", () => {
    const history = [...rows, {date:"2019-01-02",tokens:888,sessions:1}]
        .sort((a, b) => a.date.localeCompare(b.date));
    const view = series(history, today, 3, {first:"2019-01-02",complete:true});
    assert.equal(view.samples.length, 7);
    assert.equal(view.samples[0].value, 888);
    assert.equal(view.total, history.reduce((sum, row) => sum + row.tokens, 0));
});

test("binding inputs can be temporarily unset during a Qt property update", () => {
    assert.equal(series([], undefined, 0, {}), null);
    assert.equal(series([], today, 0, undefined), null);
});
