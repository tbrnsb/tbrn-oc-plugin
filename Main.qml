import QtQuick
import Quickshell.Io
import "Activity.js" as Activity

Item {
    id: root
    visible: false

    property var settings: ({})
    property bool open: false
    property var record: null
    property string failure: ""
    property double attemptedAt: 0
    property int revision: 0

    readonly property bool busy: watchdog.running || runner.running
    readonly property bool showNames: settings.showNames === true
    readonly property bool useCli: settings.useCli === true
    readonly property bool showToday: settings.showToday === true
    readonly property string options: String(showNames) + ":" + String(useCli)
    readonly property int intervalSec: {
        const value = settings.refreshIntervalSec
        if (typeof value !== "number" || !Number.isFinite(value)) return 900
        return Math.max(30, Math.min(3600, Math.round(value / 30) * 30))
    }
    readonly property string scriptPath: decodeURIComponent(String(Qt.resolvedUrl("collect.py")).replace(/^file:\/\//, ""))

    property string runOptions: ""
    property string output: ""
    property bool timedOut: false
    property bool pending: false
    property bool ready: false

    function ensureFresh() {
        if (!ready || busy) return
        const now = new Date()
        const calendarChanged = record && !failure && (record.coverage.today !== Activity.key(now)
            || record.coverage.offsetMinutes !== -now.getTimezoneOffset())
        if (calendarChanged || !attemptedAt || now.getTime() - attemptedAt >= intervalSec * 1000)
            start(false)
    }

    function start(manual) {
        if (busy) {
            if (manual) pending = true
            return
        }
        output = ""
        timedOut = false
        runOptions = options
        const command = ["/usr/bin/python3", scriptPath]
        if (showNames) command.push("--names")
        if (useCli) command.push("--cli")
        if (manual) command.push("--fresh")
        attemptedAt = Date.now()
        watchdog.restart()
        launchTimer.restart()
        runner.exec(command)
    }

    function finish(code) {
        watchdog.stop()
        launchTimer.stop()
        killTimer.stop()
        if (runOptions !== options) {
            pending = pending || open || showToday
        } else if (timedOut) {
            failure = "timeout"
        } else if (code !== 0 || !output || output.length > 2500000) {
            failure = "collector_failed"
        } else {
            try {
                const parsed = JSON.parse(output)
                if (!Activity.valid(parsed)) failure = "collector_invalid"
                else if (parsed.status === "error" || parsed.status === "unavailable")
                    failure = parsed.reason
                else {
                    record = parsed
                    failure = ""
                    revision++
                }
            } catch (_) {
                failure = "collector_invalid"
            }
        }
        output = ""
        if (pending) {
            pending = false
            Qt.callLater(function() { if (root.ready) root.start(true) })
        }
    }

    onOpenChanged: if (open) ensureFresh()
    onShowTodayChanged: if (showToday) ensureFresh()
    onOptionsChanged: {
        if (!ready) return
        // Drop name-bearing results immediately if privacy settings changed.
        record = null
        attemptedAt = 0
        failure = ""
        if (!busy && (open || showToday)) ensureFresh()
    }

    Component.onCompleted: {
        ready = true
        if (open || showToday) ensureFresh()
    }
    Component.onDestruction: {
        ready = false
        if (runner.running) runner.signal(15)
    }

    Process {
        id: runner
        stdout: StdioCollector {
            waitForEnd: true
            onStreamFinished: root.output = text
        }
        onStarted: launchTimer.stop()
        onExited: function(exitCode, exitStatus) {
            Qt.callLater(function() { if (root.ready) root.finish(exitStatus === 0 ? exitCode : -1) })
        }
    }
    Timer {
        id: launchTimer
        interval: 1500
        onTriggered: if (!runner.running) root.finish(-1)
    }

    Timer {
        interval: root.intervalSec * 1000
        repeat: true
        running: (root.open || root.showToday) && root.settings.autoRefresh !== false
        onTriggered: root.ensureFresh()
    }
    Timer {
        id: watchdog
        interval: 24000
        onTriggered: {
            root.timedOut = true
            root.failure = "timeout"
            if (runner.running) {
                runner.signal(15)
                killTimer.start()
            } else root.finish(-1)
        }
    }
    Timer {
        id: killTimer
        interval: 800
        onTriggered: if (runner.running) runner.signal(9)
    }
}
