.pragma library

function parseDate(key) {
    const p = key.split("-").map(Number)
    return new Date(p[0], p[1] - 1, p[2], 12, 0, 0)
}

function step(date, days) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days, 12, 0, 0)
}

function key(date) {
    return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"),
        String(date.getDate()).padStart(2, "0")].join("-")
}

function addMonth(d) {
    return new Date(d.getFullYear(), d.getMonth() + 1, 1, 12)
}

function addYear(d) {
    return new Date(d.getFullYear() + 1, 0, 1, 12)
}

function series(rows, todayKey, range, coverage) {
    if (!validDate(todayKey) || !coverage || !Array.isArray(rows)) return null
    const limits = [7, 28, 364]
    const today = parseDate(todayKey)
    const first = range < 3 ? step(today, 1 - limits[range])
        : coverage.first ? parseDate(coverage.first) : today
    const months = (today.getFullYear() - first.getFullYear()) * 12 + today.getMonth() - first.getMonth()
    let next = d => step(d, range === 0 ? 1 : 7)
    if (range === 3)
        next = months > 47 ? addYear : months > 0 ? addMonth : d => step(d, 1)
    const samples = []
    const byDate = rows.filter(row => row.date >= key(first) && row.date <= todayKey)
    let i = 0, peak = 0, total = 0, sessions = 0
    for (let start = first; start <= today;) {
        const after = next(start), expected = step(after, -1)
        const end = expected > today ? today : expected
        const endKey = key(end)
        let value = 0, count = 0
        while (i < byDate.length && byDate[i].date <= endKey) {
            value += byDate[i].tokens
            count += byDate[i].sessions
            i++
        }
        samples.push({ start, end, value, count, complete: expected < today,
            unknown: count === 0 && !coverage.complete })
        total += value
        sessions += count
        peak = Math.max(peak, value)
        start = after
    }
    return { samples, peak, total, sessions, days: byDate.length, first, today }
}

function validDate(value) {
    return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)
        && Number.isFinite(parseDate(value).getTime()) && key(parseDate(value)) === value
}

function number(v) { return Number.isFinite(v) && v >= 0 && v <= Number.MAX_SAFE_INTEGER }

function valid(r) {
    if (!r || r.schemaVersion !== 3 || !["ready", "empty", "partial", "unavailable", "error"].includes(r.status)
            || !Number.isFinite(Date.parse(r.attemptedAt)) || typeof r.reason !== "string")
        return false
    if (r.status === "error" || r.status === "unavailable")
        return true
    const c = r.coverage
    const a = r.allTime
    const s = r.stats
    if (!r.source || r.source.scope !== "all" || !c || !a || !s
            || !Number.isFinite(Date.parse(r.generatedAt)) || !validDate(c.today)
            || !Number.isFinite(c.offsetMinutes) || typeof c.complete !== "boolean"
            || ![c.undated, a.sessions, a.tokens, a.datedTokens, s.bestStreak, s.currentStreak,
                s.activeDays, s.subagents].every(number)
            || ![a.cost, a.additions, a.deletions, s.prompts].every(x => x === null || number(x))
            || !a.components || Object.values(a.components).some(x => x !== null && !number(x)))
        return false
    if (!Array.isArray(r.hours) || r.hours.length !== 24 || !r.hours.every(number)
            || !Array.isArray(r.daily) || r.daily.length > 23000)
        return false
    if (r.daily.length && (r.daily[0]?.date !== c.first || r.daily[r.daily.length - 1]?.date !== c.last))
        return false
    let previous = "", tokens = 0, sessions = 0
    for (const row of r.daily) {
        if (!row || !validDate(row.date) || row.date <= previous || row.date > c.today
                || !number(row.tokens) || !number(row.sessions))
            return false
        tokens += row.tokens
        sessions += row.sessions
        previous = row.date
    }
    if (tokens !== a.datedTokens || tokens > a.tokens || sessions + c.undated !== a.sessions)
        return false
    const label = v => typeof v === "string" && v.length <= 120
    const rowCheck = {
        models: row => label(row.name) && label(row.provider) && number(row.tokens),
        agents: row => label(row.name) && number(row.sessions),
        subagents: row => label(row.name) && number(row.sessions),
        providers: row => label(row.name) && number(row.sessions),
        dispatch: row => label(row.from) && label(row.to) && number(row.count),
        tools: row => label(row.name) && number(row.calls)
    }
    return Object.entries(rowCheck).every(([field, check]) => Array.isArray(r[field])
        && r[field].length <= 64 && r[field].every(row => row && check(row)))
}
