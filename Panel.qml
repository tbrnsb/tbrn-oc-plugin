pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import qs.Commons as Commons
import qs.Ui as Ui
import "Activity.js" as Activity

Ui.Panel {
    id: root
    moduleName: "tbrn.oc-plugin"
    ipcTarget: root.moduleName
    manageIpc: false
    implicitWidth: robotButton.implicitWidth
    implicitHeight: robotButton.implicitHeight

    readonly property var style: Commons.Style
    readonly property var popupPalette: Commons.Color.popups
    readonly property color ink: popupPalette.text
    readonly property color paper: Qt.rgba(popupPalette.background.r, popupPalette.background.g,
        popupPalette.background.b, 1)
    readonly property color signalInk: Commons.Color.urgent
    readonly property var rec: usage.record
    readonly property var all: rec?.allTime ?? ({})
    readonly property var stats: rec?.stats ?? ({})
    readonly property var coverage: rec?.coverage ?? ({})
    readonly property bool dataReady: !!(rec && all.sessions > 0)
    readonly property bool hasWarning: usage.failure !== "" || rec?.status === "partial"
    readonly property var locale: Qt.locale(Commons.I18n.formatLocale)
    readonly property var tabs: [words.t("activity"), words.t("agents"), words.t("totals")]
    readonly property var ranges: [words.t("days7"), words.t("days28"), words.t("weeks52"), words.t("allTime")]
    readonly property var rangeKeys: ["7d", "28d", "52w", "all"]
    readonly property int defaultRange: Math.max(0, rangeKeys.indexOf(root.setting("defaultRange", "7d")))
    readonly property var timeline: {
        const reading = root.rec
        return root.opened && reading?.allTime.sessions
            ? Activity.series(reading.daily, reading.coverage.today, root.range, reading.coverage)
            : null
    }

    property int tab: 0
    property int chosenRange: -1
    readonly property int range: chosenRange < 0 ? defaultRange : chosenRange
    property bool help: false
    property var positions: [0, 0, 0]

    onOpenedChanged: {
        if (!opened) {
            if (help) {
                help = false
                body.contentY = body.clamp(positions[tab])
            }
            return
        }
        const destination = ["activity", "agents", "totals"].indexOf(root.setting("openTab", "last"))
        if (destination >= 0) root.selectTab(destination)
    }

    Commons.Translations { id: words; directory: Qt.resolvedUrl("i18n") }
    Main {
        id: usage
        settings: root.settings
        open: root.opened
    }

    function space(n) { return style.space(n) }
    function wash(alpha) { return Qt.rgba(ink.r, ink.g, ink.b, alpha) }
    function fmt(n, decimals = 0) {
        return typeof n === "number" && Number.isFinite(n)
            ? n.toLocaleString(root.locale, "f", decimals) : words.t("unavailable")
    }
    function compact(n) {
        if (typeof n !== "number") return fmt(n)
        for (const [scale, suffix] of [[1e9, "B"], [1e6, "M"], [1e3, "K"]])
            if (n >= scale) return fmt(n / scale, 1) + suffix
        return fmt(n)
    }
    function plural(key, n) { return words.tn(key, n).arg(fmt(n)) }
    function label(value) {
        const match = /^(Model|Provider|Agent|Tool) (\d+)$/.exec(value)
        if (match) return words.t("alias" + match[1]).arg(fmt(Number(match[2])))
        return value === "?" ? words.t("unknown") : value
    }
    function dateText(date, format = "d MMM yyyy") { return locale.toString(date, format) }
    function hourText(hour) { return locale.toString(new Date(2000, 0, 1, hour), "HH:mm") }
    function bounds(a, b) {
        return a.getTime() === b.getTime() ? dateText(a)
            : words.t("bounds").arg(dateText(a, a.getFullYear() === b.getFullYear() ? "d MMM" : "d MMM yyyy"))
                .arg(dateText(b))
    }
    function timeText(stamp) {
        return locale.toString(new Date(stamp), "d MMM · HH:mm")
    }
    function statusText() {
        if (usage.busy) return words.t("reading")
        if (usage.failure) return words.t(rec ? "stale" : "readFailed")
        if (rec) return words.t("updated").arg(timeText(rec.generatedAt))
        return words.t("local")
    }
    function warningText() {
        const reason = usage.failure || rec?.reason || ""
        if (!reason) return ""
        const key = ["db_missing", "db_busy", "db_corrupt", "db_schema", "db_access", "db_read",
            "migration_gap", "undated_sessions", "tool_data", "tool_timeout", "cli_missing", "cli_failed",
            "cli_invalid", "cli_timeout", "timeout"].includes(reason) ? reason : "collector_failed"
        return words.t(key)
    }
    function selectTab(index) {
        const target = (index + tabs.length) % tabs.length
        if (target === tab && !help) return
        if (!help && body) positions[tab] = body.contentY
        tab = target
        help = false
        Qt.callLater(function() { if (root.opened) body.contentY = body.clamp(root.positions[root.tab]) })
    }
    function toggleHelp() {
        if (!help) positions[tab] = body.contentY
        help = !help
        Qt.callLater(function() {
            body.contentY = root.help ? 0 : body.clamp(root.positions[root.tab])
            helpButton.forceActiveFocus()
        })
    }
    function closeOrBack() { if (help) toggleHelp(); else root.close() }

    Timer {
        interval: 60000
        repeat: true
        running: (root.opened || usage.showToday) && usage.settings.autoRefresh !== false
        onTriggered: {
            if (!root.rec || usage.failure) return
            const now = new Date()
            if (Activity.key(now) !== root.coverage.today || -now.getTimezoneOffset() !== root.coverage.offsetMinutes)
                usage.ensureFresh()
        }
    }

    Commons.ShellIpc {
        target: root.ipcTarget
        function open(): void { root.open() }
        function show(): void { root.open() }
        function close(): void { root.close() }
        function hide(): void { root.close() }
        function toggle(): void { root.toggle() }
        function next(): string { root.selectTab(root.tab + 1); return "ok" }
        function refresh(): string { usage.start(true); return "ok" }
        function status(): string {
            return JSON.stringify({open: root.opened, tab: root.tab, range: root.range,
                busy: usage.busy, refreshed: usage.revision, state: usage.failure ? (root.rec ? "stale" : "error")
                    : root.rec?.status ?? "idle",
                ageSeconds: root.rec ? Math.max(0, Math.floor((Date.now() - Date.parse(root.rec.generatedAt)) / 1000)) : null})
        }
    }

    function terminal() {
        // The host chooses the configured terminal. Try stock fallbacks if it fails.
        Commons.Util.execDetached("omarchy launch terminal || foot || xterm")
        root.close()
    }

    component Robot: Item {
        id: mark
        property color ink
        Rectangle {
            anchors.centerIn: parent
            width: Math.round(mark.width * 0.78)
            height: Math.round(mark.height * 0.65)
            radius: Math.round(mark.width * 0.14)
            color: "transparent"
            border.color: mark.ink
            border.width: Math.max(1, Math.round(mark.width * 0.09))
        }
        Repeater {
            model: [.34, .58]
            Rectangle {
                required property real modelData
                x: Math.round(mark.width * modelData)
                y: Math.round(mark.height * .37)
                width: Math.max(1, Math.round(mark.width * .09))
                height: width
                color: mark.ink
                radius: width / 2
            }
        }
        Rectangle {
            width: Math.round(mark.width * .3)
            height: Math.max(1, Math.round(mark.width * .07))
            anchors.horizontalCenter: parent.horizontalCenter
            y: Math.round(mark.height * .59)
            color: mark.ink
        }
    }

    Ui.BarIconButton {
        id: robotButton
        anchors.fill: parent
        bar: root.bar
        active: root.opened
        useActiveColor: false
        iconComponent: Component {
            Robot {
                width: root.style.bar.iconCanvas
                height: width
                ink: root.barForeground
            }
        }
        labelText: !vertical && usage.showToday && !usage.failure && root.coverage.complete
            && root.rec?.daily.length && root.coverage.last === root.coverage.today
            ? root.compact(root.rec.daily[root.rec.daily.length - 1].tokens) : ""
        tooltipText: words.t("barTip").arg(root.statusText())
        Accessible.role: Accessible.Button
        Accessible.name: words.t("barName")
        Accessible.description: tooltipText
        Accessible.onPressAction: root.toggle()
        onPressed: function(button) {
            if (button === Qt.RightButton) root.terminal()
            else if (button === Qt.MiddleButton) root.selectTab(root.tab + 1)
            else root.toggle()
        }
    }

    component Ink: Text {
        color: root.ink
        textFormat: Text.PlainText
        font.family: root.style.font.family
        font.pixelSize: root.style.font.body
        wrapMode: Text.Wrap
    }

    component Heading: Ink {
        width: parent.width
        font.bold: true
        font.pixelSize: root.style.font.subtitle
        Accessible.role: Accessible.Heading
    }

    component Note: Ink {
        width: parent.width
        font.pixelSize: root.style.font.bodySmall
    }

    component Action: Controls.Button {
        id: control
        property bool selected: false
        property bool understated: false
        property int labelSize: root.style.font.body
        implicitHeight: Math.max(root.space(32), actionLabel.implicitHeight + root.space(10))
        implicitWidth: Math.max(root.space(32), actionLabel.implicitWidth + root.space(16))
        leftPadding: root.space(6)
        rightPadding: root.space(6)
        topPadding: root.space(4)
        bottomPadding: root.space(4)
        focusPolicy: Qt.StrongFocus
        Accessible.name: text
        Accessible.checkable: checkable
        Accessible.checked: selected
        onActiveFocusChanged: if (activeFocus) body.reveal(control)
        Keys.onReturnPressed: if (enabled) clicked()
        Keys.onEnterPressed: if (enabled) clicked()
        contentItem: Ink {
            id: actionLabel
            text: control.text
            color: control.selected ? root.paper : root.ink
            font.bold: control.selected
            font.pixelSize: control.labelSize
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            color: control.selected ? root.ink : control.down ? root.wash(0.18)
                : control.hovered ? root.wash(0.09) : "transparent"
            border.color: control.activeFocus ? (control.selected ? root.paper : root.ink)
                : control.understated || control.selected ? "transparent" : root.wash(0.46)
            border.width: control.activeFocus ? 2 : 1
            radius: root.space(3)
        }
    }

    component Rule: Rectangle {
        implicitHeight: 1
        implicitWidth: parent.width
        width: implicitWidth
        height: 1
        color: root.wash(0.20)
    }

    component Metric: Column {
        id: metric
        required property string caption
        required property string value
        property bool hero: false
        spacing: root.space(3)
        Ink {
            width: parent.width
            text: metric.value
            font.bold: true
            font.pixelSize: metric.hero ? root.style.font.display : root.style.font.heading
        }
        Note { text: metric.caption }
    }

    component DataRow: RowLayout {
        id: row
        required property string title
        required property string value
        width: parent.width
        spacing: root.space(12)
        Ink { Layout.fillWidth: true; text: row.title }
        Ink {
            Layout.maximumWidth: row.width * .47
            text: row.value
            font.bold: true
            horizontalAlignment: Text.AlignRight
        }
    }

    component Ranking: Column {
        id: list
        required property string title
        required property var entries
        required property string metric
        property real denominator: 0
        property bool expanded: false
        property int limit: 3
        width: parent.width
        spacing: root.space(8)
        Heading { text: list.title }
        Note { visible: list.entries.length === 0; text: words.t("none") }
        Repeater {
            model: list.visible ? list.entries.slice(0, list.expanded ? list.entries.length : list.limit) : []
            DataRow {
                required property var modelData
                title: list.metric === "count"
                    ? words.t("dispatchRow").arg(root.label(modelData.from)).arg(root.label(modelData.to))
                    : list.metric === "tokens" && modelData.provider !== "?"
                        ? words.t("modelRow").arg(root.label(modelData.name)).arg(root.label(modelData.provider))
                        : root.label(modelData.name)
                value: root.fmt(modelData[list.metric])
            }
        }
        Note {
            visible: list.denominator > 0
            text: words.t("recordedCount").arg(root.fmt(list.denominator))
        }
        Action {
            id: more
            visible: list.entries.length > list.limit
            text: list.expanded ? words.t("showFewer") : words.t("showRows").arg(root.fmt(list.entries.length))
            onClicked: {
                list.expanded = !list.expanded
                Qt.callLater(function() { body.reveal(more) })
            }
        }
    }

    component Plot: Column {
        id: plot
        required property var points
        required property real peak
        required property bool hourly
        property int selected: initialPoint()
        width: parent.width
        spacing: root.space(6)
        onPointsChanged: selected = initialPoint()

        function initialPoint() {
            return hourly ? Math.max(0, points.findIndex(point => point.value === peak))
                : Math.max(0, points.length - 1)
        }

        function describe(i) {
            const point = points[i]
            if (!point) return ""
            if (hourly) return words.t("hourValue").arg(root.hourText(i))
                .arg(root.plural("sessionsCount", point.value))
            const date = root.bounds(point.start, point.end)
            if (point.unknown) return words.t("unknownPoint").arg(date)
            const summary = words.t("plotValue").arg(date).arg(root.fmt(point.value))
            return point.complete ? summary : words.t("ongoingPoint").arg(summary)
        }

        Item {
            id: plotArea
            width: parent.width
            height: root.space(plot.hourly ? 58 : 83)
            activeFocusOnTab: true
            Accessible.role: Accessible.Slider
            Accessible.name: words.t(plot.hourly ? "hourChart" : "tokenChart")
            Accessible.description: plot.describe(plot.selected)
            Accessible.onIncreaseAction: plot.selected = Math.min(plot.selected + 1, plot.points.length - 1)
            Accessible.onDecreaseAction: plot.selected = Math.max(plot.selected - 1, 0)
            onActiveFocusChanged: if (activeFocus) body.reveal(plot)
            function move(delta) { plot.selected = Math.max(0, Math.min(plot.selected + delta, plot.points.length - 1)) }
            Keys.onLeftPressed: move(Commons.I18n.rightToLeft ? 1 : -1)
            Keys.onRightPressed: move(Commons.I18n.rightToLeft ? -1 : 1)
            Keys.onPressed: function(event) {
                if (event.key === Qt.Key_Home) plot.selected = 0
                else if (event.key === Qt.Key_End) plot.selected = plot.points.length - 1
                else return
                event.accepted = true
            }
            Rectangle {
                anchors.fill: parent
                color: "transparent"
                border.color: root.ink
                border.width: plotArea.activeFocus ? 1 : 0
            }
            Row {
                id: bars
                anchors.fill: parent
                anchors.margins: 3
                spacing: Math.min(root.space(4), width / Math.max(1, plot.points.length * 3))
                Repeater {
                    model: plot.visible ? plot.points : []
                    Item {
                        id: bar
                        required property var modelData
                        required property int index
                        width: Math.max(0, (bars.width - (plot.points.length - 1) * bars.spacing) / Math.max(1, plot.points.length))
                        height: bars.height
                        HoverHandler { onHoveredChanged: if (hovered) plot.selected = bar.index }
                        TapHandler {
                            onTapped: {
                                plot.selected = bar.index
                                plotArea.forceActiveFocus()
                            }
                        }
                        Rectangle {
                            anchors.bottom: parent.bottom
                            width: parent.width
                            height: Math.max(2, Math.round(bar.height * bar.modelData.value / Math.max(1, plot.peak)))
                            visible: !bar.modelData.unknown
                            color: bar.modelData.value > 0 ? root.wash(plot.selected === bar.index ? 1 : .66)
                                : root.wash(plot.selected === bar.index ? .75 : .46)
                        }
                    }
                }
            }
        }
        Row {
            id: dayLabels
            visible: !plot.hourly && plot.points.length === 7
            width: parent.width
            Repeater {
                model: dayLabels.visible ? plot.points : []
                Note {
                    required property var modelData
                    width: dayLabels.width / 7
                    horizontalAlignment: Text.AlignHCenter
                    text: root.dateText(modelData.start, "ddd")
                    Accessible.ignored: true
                }
            }
        }
        Note { text: plot.describe(plot.selected) }
        Action {
            id: chartRows
            visible: plot.points.length > 1
            text: listView.visible ? words.t("hideValues") : words.t("showValues")
            onClicked: {
                listView.visible = !listView.visible
                if (!listView.visible) body.reveal(chartRows)
            }
        }
        Column {
            id: listView
            visible: false
            width: parent.width
            spacing: root.space(4)
            Repeater {
                model: listView.visible ? plot.points.length : 0
                Note {
                    required property int index
                    text: plot.describe(index)
                }
            }
        }
    }

    Ui.KeyboardPanel {
        id: panel
        anchorItem: robotButton
        owner: root
        bar: root.bar
        open: root.opened
        focusTarget: surface
        contentWidth: panel.fittedContentWidth(Math.max(root.space(432), root.style.font.body * 27))
        contentHeight: panel.fittedContentHeight(Math.max(header.implicitHeight + root.space(84),
            header.implicitHeight + bodyColumn.implicitHeight + root.space(12)), root.space(590))

        Item {
            id: surface
            width: parent.width
            height: parent.height
            Keys.priority: Keys.AfterItem
            Keys.onPressed: function(event) {
                const modified = event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)
                if (modified) return
                switch (event.key) {
                case Qt.Key_Escape: root.closeOrBack(); break
                case Qt.Key_F1: root.toggleHelp(); break
                case Qt.Key_R: if (!usage.busy) usage.start(true); break
                case Qt.Key_1: case Qt.Key_2: case Qt.Key_3:
                    root.selectTab(event.key - Qt.Key_1); break
                case Qt.Key_Left: case Qt.Key_Right:
                    if (root.help) return
                    root.selectTab(root.tab + ((event.key === Qt.Key_Right) !== Commons.I18n.rightToLeft ? 1 : -1))
                    break
                case Qt.Key_Up: body.moveBy(-root.space(48)); break
                case Qt.Key_Down: body.moveBy(root.space(48)); break
                case Qt.Key_PageUp: body.moveBy(-body.height * .85); break
                case Qt.Key_PageDown: body.moveBy(body.height * .85); break
                case Qt.Key_Home: body.contentY = 0; break
                case Qt.Key_End: body.contentY = body.clamp(body.contentHeight); break
                default: return
                }
                event.accepted = true
            }

            Column {
                id: header
                width: parent.width
                spacing: root.space(8)
                RowLayout {
                    width: parent.width
                    spacing: root.space(6)
                    Robot {
                        Layout.preferredWidth: root.space(24)
                        Layout.preferredHeight: root.space(24)
                        ink: root.ink
                    }
                    Ink {
                        Layout.fillWidth: true
                        text: "OpenCode"
                        font.bold: true
                        font.pixelSize: root.style.font.heading
                        Accessible.role: Accessible.Heading
                    }
                    Action {
                        text: words.t("refresh")
                        enabled: !usage.busy
                        onClicked: usage.start(true)
                    }
                    Action {
                        id: helpButton
                        text: words.t("keys")
                        Accessible.name: words.t("keyboardHelp")
                        selected: root.help
                        onClicked: root.toggleHelp()
                    }
                    Action {
                        text: "×"
                        labelSize: root.style.font.heading
                        Accessible.name: words.t("close")
                        understated: true
                        onClicked: root.close()
                    }
                }
                RowLayout {
                    width: parent.width
                    spacing: root.space(6)
                    Rectangle {
                        visible: root.hasWarning
                        Layout.preferredWidth: root.space(5)
                        Layout.preferredHeight: root.space(5)
                        color: root.signalInk
                        radius: width / 2
                    }
                    Note {
                        Layout.fillWidth: true
                        text: root.statusText()
                        Accessible.role: Accessible.StatusBar
                    }
                }
                RowLayout {
                    width: parent.width
                    spacing: root.space(4)
                    Repeater {
                        model: root.tabs
                        Action {
                            required property int index
                            required property string modelData
                            Layout.fillWidth: true
                            Layout.preferredWidth: 100
                            text: modelData
                            checkable: true
                            checked: selected
                            selected: !root.help && root.tab === index
                            Accessible.role: Accessible.PageTab
                            onClicked: root.selectTab(index)
                        }
                    }
                }
                Rule {}
            }

            Flickable {
                id: body
                anchors { top: header.bottom; topMargin: root.space(10); left: parent.left; right: parent.right; bottom: parent.bottom }
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                interactive: contentHeight > height
                contentWidth: width
                contentHeight: bodyColumn.implicitHeight + root.space(2)
                Controls.ScrollBar.vertical: Controls.ScrollBar { policy: Controls.ScrollBar.AsNeeded }
                function clamp(value) { return Math.max(0, Math.min(value, contentHeight - height)) }
                function moveBy(delta) { contentY = clamp(contentY + delta) }
                function reveal(item) {
                    if (!item || !root.opened || !bodyColumn.isAncestorOf(item)) return
                    const top = item.mapToItem(bodyColumn, 0, 0).y
                    if (top < contentY) contentY = clamp(top - root.space(4))
                    else if (top + item.height > contentY + height)
                        contentY = clamp(top + item.height - height + root.space(4))
                }

                Column {
                    id: bodyColumn
                    width: Math.max(0, body.width - root.space(12))
                    spacing: root.space(14)
                    function isAncestorOf(item) {
                        for (let p = item.parent; p; p = p.parent)
                            if (p === bodyColumn) return true
                        return false
                    }

                    Column {
                        visible: root.help
                        width: parent.width
                        spacing: root.space(10)
                        Heading { text: words.t("keyboardHelp") }
                        DataRow { title: words.t("tabsAction"); value: "1 / 2 / 3" }
                        DataRow { title: words.t("nextChoice"); value: "← / →" }
                        DataRow { title: words.t("focusAction"); value: "Tab / Shift+Tab" }
                        DataRow { title: words.t("activateAction"); value: "Enter / Space" }
                        DataRow { title: words.t("scrollAction"); value: "↑ / ↓ / PgUp / PgDn" }
                        DataRow { title: words.t("endsAction"); value: "Home / End" }
                        DataRow { title: words.t("refresh"); value: "R" }
                        DataRow { title: words.t("keyboardHelp"); value: "F1" }
                        DataRow { title: words.t("close"); value: "Esc" }
                        Action { text: words.t("terminal"); onClicked: root.terminal() }
                    }

                    Column {
                        visible: !root.help && root.warningText() !== ""
                        width: parent.width
                        spacing: root.space(4)
                        Note { text: root.warningText() }
                        Note {
                            visible: !!(root.rec && usage.failure)
                            text: root.rec ? words.t("lastRead").arg(root.timeText(root.rec.generatedAt)) : ""
                        }
                    }

                    Column {
                        visible: !root.help && !root.dataReady && !root.hasWarning
                        width: parent.width
                        spacing: root.space(5)
                        Heading { text: words.t(root.rec ? "emptyTitle" : "firstRead") }
                        Note { text: words.t(root.rec ? "emptyBody" : "firstBody") }
                    }

                    Column {
                        id: activity
                        visible: !root.help && root.dataReady && root.tab === 0
                        width: parent.width
                        spacing: root.space(12)
                        Metric {
                            width: parent.width
                            hero: true
                            value: words.t("tokens").arg(root.compact(root.timeline?.total))
                            caption: root.timeline ? root.bounds(root.timeline.first, root.timeline.today) : ""
                        }
                        GridLayout {
                            id: periods
                            width: parent.width
                            columns: width < root.style.font.body * 28 ? 2 : 4
                            columnSpacing: root.space(4)
                            rowSpacing: root.space(4)
                            Repeater {
                                id: rangeButtons
                                model: root.ranges
                                Action {
                                    id: rangeAction
                                    required property int index
                                    required property string modelData
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 100
                                    text: modelData
                                    checkable: true
                                    checked: selected
                                    selected: root.range === index
                                    Accessible.description: words.t("range")
                                    onClicked: root.chosenRange = index
                                    function move(delta) {
                                        root.chosenRange = (index + delta + root.ranges.length) % root.ranges.length
                                        rangeButtons.itemAt(root.chosenRange)?.forceActiveFocus()
                                    }
                                    Keys.onLeftPressed: move(Commons.I18n.rightToLeft ? 1 : -1)
                                    Keys.onRightPressed: move(Commons.I18n.rightToLeft ? -1 : 1)
                                    Keys.onPressed: function(event) {
                                        if (event.key === Qt.Key_Home) rangeAction.move(-rangeAction.index)
                                        else if (event.key === Qt.Key_End)
                                            rangeAction.move(root.ranges.length - 1 - rangeAction.index)
                                        else return
                                        event.accepted = true
                                    }
                                }
                            }
                        }
                        Plot {
                            visible: !!(root.timeline && root.timeline.peak)
                            hourly: false
                            points: root.timeline?.samples ?? []
                            peak: root.timeline?.peak ?? 0
                        }
                        Note {
                            visible: !root.timeline?.peak
                            text: words.t(root.coverage.complete ? "noTokens" : "unknownTokens")
                        }
                        Grid {
                            id: summary
                            width: parent.width
                            columns: width < root.style.font.body * 27 ? 1 : 3
                            columnSpacing: root.space(12)
                            rowSpacing: root.space(6)
                            readonly property real metricWidth: (width - (columns - 1) * columnSpacing) / columns
                            Metric {
                                width: summary.metricWidth
                                value: root.fmt(root.timeline?.sessions)
                                caption: words.t("sessions")
                            }
                            Metric {
                                width: summary.metricWidth
                                value: root.fmt(root.timeline?.days)
                                caption: words.t("activeDays")
                            }
                            Metric {
                                width: summary.metricWidth
                                value: root.plural("daysCount", root.stats.currentStreak ?? 0)
                                caption: words.t("current")
                            }
                        }
                        Note {
                            text: words.t("bestLifetime").arg(root.plural("daysCount", root.stats.bestStreak ?? 0))
                        }
                        Rule {}
                        Ranking {
                            title: words.t("models")
                            metric: "tokens"
                            entries: root.rec?.models ?? []
                            denominator: root.all.tokens ?? 0
                        }
                    }

                    Column {
                        visible: !root.help && root.dataReady && root.tab === 1
                        width: parent.width
                        spacing: root.space(12)
                        readonly property var counts: root.rec?.hours ?? []
                        readonly property int peak: Math.max(0, ...counts)
                        id: agents
                        Heading { text: words.t("starts") }
                        Note {
                            text: agents.peak ? words.t("peak").arg(root.hourText(agents.counts.indexOf(agents.peak)))
                                .arg(root.plural("sessionsCount", agents.peak)) : words.t("noDatedSessions")
                        }
                        Plot {
                            visible: agents.peak > 0
                            points: agents.counts.map(v => ({value: v}))
                            hourly: true
                            peak: agents.peak
                        }
                        Rule {}
                        Ranking {
                            title: words.t("lead"); metric: "sessions"; entries: root.rec?.agents ?? []
                            denominator: (root.all.sessions ?? 0) - (root.stats.subagents ?? 0)
                        }
                        Ranking {
                            title: words.t("handoffs"); metric: "count"; entries: root.rec?.dispatch ?? []
                            denominator: root.stats.subagents ?? 0
                        }
                        Ranking {
                            title: words.t("subagents"); metric: "sessions"; entries: root.rec?.subagents ?? []
                            denominator: root.stats.subagents ?? 0
                        }
                    }

                    Column {
                        visible: !root.help && root.dataReady && root.tab === 2
                        width: parent.width
                        spacing: root.space(9)
                        Metric {
                            width: parent.width
                            hero: true
                            value: words.t("tokens").arg(root.compact(root.all.tokens))
                            caption: words.t("localHistory")
                        }
                        DataRow { title: words.t("sessions"); value: root.fmt(root.all.sessions) }
                        DataRow { title: words.t("totalExact"); value: root.fmt(root.all.tokens) }
                        Repeater {
                            model: ["input", "output", "reasoning", "cache_read", "cache_write"]
                            DataRow {
                                required property string modelData
                                title: words.t(modelData)
                                value: root.fmt(root.all.components?.[modelData])
                            }
                        }
                        DataRow { title: words.t("prompts"); value: root.fmt(root.stats.prompts) }
                        DataRow {
                            title: words.t("cost")
                            value: root.all.cost == null ? root.fmt(null) : words.t("usd").arg(root.fmt(root.all.cost, 4))
                        }
                        DataRow {
                            title: words.t(root.rec?.source.lines === "tools" ? "estimatedLines" : "lines")
                            value: root.all.additions == null || root.all.deletions == null ? root.fmt(null)
                                : words.t("lineValues").arg(root.fmt(root.all.additions)).arg(root.fmt(root.all.deletions))
                        }
                        Note { text: words.t("units") }
                        Rule {}
                        Ranking {
                            title: words.t("tools"); metric: "calls"; entries: root.rec?.tools ?? []
                            denominator: root.rec?.source.calls ?? 0
                        }
                        Ranking {
                            title: words.t("providers"); metric: "sessions"; entries: root.rec?.providers ?? []
                            denominator: root.all.sessions ?? 0
                        }
                        Column {
                            visible: ["available", "cached"].includes(root.rec?.source.cli)
                            width: parent.width
                            spacing: root.space(6)
                            Rule {}
                            Heading { text: words.t("cli") }
                            Note { text: words.t("cliScope") }
                            DataRow { title: words.t("sessions"); value: root.fmt(root.stats.oc_sessions) }
                            DataRow { title: words.t("prompts"); value: root.fmt(root.stats.oc_prompts) }
                            DataRow { title: words.t("steps"); value: root.fmt(root.stats.oc_steps) }
                        }
                    }
                }
            }
        }
    }
}
