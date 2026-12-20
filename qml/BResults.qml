import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs

// Result workbench: session line, KPI strip, frame-time chart, analysis, inspector.
Item {
    id: page
    property var controls: null

    anchors.fill: parent
    signal newMeasurementRequested()
    signal settingsRequested()

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    readonly property string mono: Qt.platform.os === "windows" ? "Consolas" : "DejaVu Sans Mono"
    readonly property int inspectorWidth: Math.min(360, Math.max(280, width * 0.32))
    readonly property string promptState: controls ? controls.promptState : ""
    readonly property bool savingRun: controls ? controls.savingRun : false
    readonly property string saveNote: controls ? controls.saveNote : ""
    function snapshot() {
        if (controls) return controls.chartSnapshot()
        return {times: results.xs, values: results.ys, spikes: results.spikes_x, spikeValues: results.spikes_y}
    }
    property string copyStatus: ""
    property int hoverIndex: -1

    Timer {
        id: aiTimer
        interval: 2000
        onTriggered: page.copyStatus = ""
    }

    // One wrapped text per list instead of one Text per entry: a Column only
    // lays out the children it knew about, so Repeater delegates added after
    // the page was shown could keep y == 0 and paint on top of the heading.
    function bulletLines(lines, prefix) {
        const list = lines || [];
        const rows = [];
        for (let index = 0; index < list.length; index += 1)
            rows.push(prefix + list[index]);
        return rows.join("\n");
    }

    function severityColor(severity) {
        if (severity === "error")
            return page.c.error;
        if (severity === "warn")
            return page.c.warn;
        return page.c.sub;
    }

    Loader {
        id: promptDialog
        active: false
        sourceComponent: FileDialog {
            title: page.t["ai.save"]
            fileMode: FileDialog.SaveFile
            nameFilters: ["Markdown (*.md)", "Text (*.txt)"]
            defaultSuffix: selectedNameFilter.index === 1 ? "txt" : "md"
            onAccepted: page.controls.saveAiPrompt(selectedFile)
        }
    }

    Row {
        visible: results.ready && !results.busy
        anchors.fill: parent
        anchors.margins: 16
        spacing: 16

        Flickable {
            id: reportScroll
            objectName: "bReportScroll"
            boundsBehavior: Flickable.StopAtBounds
            Keys.onPressed: event => {
                if (event.key === Qt.Key_PageDown)
                    contentY = Math.min(Math.max(0, contentHeight - height), contentY + height * 0.8)
                else if (event.key === Qt.Key_PageUp)
                    contentY = Math.max(0, contentY - height * 0.8)
                else return
                event.accepted = true
            }
            width: parent.width - page.inspectorWidth - 16
            height: parent.height
            contentHeight: report.height
            clip: true
            ScrollBar.vertical: ScrollBar { policy: size < 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }

            Column {
                id: report
                width: parent.width - 10
                spacing: 0

                // Session line
                Item {
                    width: parent.width
                    // Long verdicts wrap; the line grows instead of spilling
                    // over the KPI strip below.
                    height: Math.max(64, sessionColumn.height + 20)
                    Column {
                        id: sessionColumn
                        width: parent.width
                        anchors.left: parent.left
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 3
                        Text {
                            width: parent.width - confidenceText.width - 32
                            text: results.title
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            color: page.c.text
                            font.pixelSize: 18
                            font.weight: Font.DemiBold
                        }
                        Text {
                            text: results.subtitle
                            color: page.c.sub
                            font.pixelSize: 12
                            width: parent.width
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                        }
                    }
                    Rectangle {
                        anchors.right: parent.right
                        y: 12
                        width: confidenceText.width + 16
                        height: 22
                        radius: 4
                        color: page.c.accentSoft
                        Text {
                            id: confidenceText
                            anchors.centerIn: parent
                            text: page.t["confidence.prefix"] + results.confidence
                            color: page.c.accentText
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                        }
                    }
                    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: page.c.border }
                }

                // KPI strip: four columns on wide windows, 2x2 on narrow ones.
                // The cells place themselves from the strip width instead of
                // relying on a Grid positioner. A Grid keeps the x positions of
                // its last layout pass: when the page was rebuilt while the
                // window was not being painted (e.g. hidden during a capture),
                // that pass ran at zero width, so all four metrics stayed
                // stacked on one spot even though the strip was wide again.
                Item {
                    id: kpiStrip
                    width: parent.width
                    height: columnCount === 4 ? 80 : 128
                    readonly property int columnCount: width < 760 ? 2 : 4

                    Repeater {
                        model: [
                            { label: page.t["metric.avg"], value: results.average_fps },
                            { label: page.t["metric.low"], value: results.low1_fps },
                            { label: page.t["metric.p95"], value: results.p95_ms },
                            { label: page.t["results.stutters"], value: results.stutterCount + " " + page.t["results.countSuffix"] }
                        ]
                        delegate: Item {
                            readonly property int column: index % kpiStrip.columnCount
                            readonly property int row: Math.floor(index / kpiStrip.columnCount)
                            width: kpiStrip.width / kpiStrip.columnCount
                            height: kpiStrip.columnCount === 4 ? 80 : 64
                            x: column * width
                            y: row * height
                            Text {
                                x: 16
                                y: 10
                                width: parent.width - 22
                                elide: Text.ElideRight
                                text: modelData.label
                                color: page.c.sub
                                font.pixelSize: 11
                                font.weight: Font.DemiBold
                                font.letterSpacing: 0.6
                            }
                            Text {
                                x: 16
                                y: 30
                                width: parent.width - 24
                                text: modelData.value
                                color: page.c.text
                                font.family: page.mono
                                font.pixelSize: report.width < 760 ? 18 : (report.width < 1000 ? 20 : 24)
                                font.weight: Font.DemiBold
                                elide: Text.ElideRight
                            }
                            Rectangle {
                                visible: index > 0
                                x: 0
                                y: 14
                                width: 1
                                height: parent.height - 28
                                color: page.c.border
                            }
                        }
                    }
                }

                // Frame-time chart
                Item {
                    width: parent.width
                    height: Math.min(330, Math.max(204, reportScroll.height - kpiStrip.height - sessionColumn.height - 40))

                    Item {
                        width: parent.width
                        height: 30

                        Text {
                            id: chartTitleLabel
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            text: page.t["chart.title"]
                            color: page.c.text
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                        }
                        Text {
                            anchors.right: parent.right
                            anchors.rightMargin: 14
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.max(0, Math.min(260, parent.width - chartTitleLabel.width - 30))
                            horizontalAlignment: Text.AlignRight
                            text: page.t["chart.aria"]
                            color: page.c.sub
                            font.pixelSize: 11
                            elide: Text.ElideRight
                        }
                    }

                    Item {
                        id: chartArea
                        objectName: "bFrameChart"
                        activeFocusOnTab: true
                        Accessible.role: Accessible.Graphic
                        Accessible.name: page.t["chart.title"]
                        Accessible.description: page.t["help.chart"]
                        Keys.onLeftPressed: results.pan_by(-0.1)
                        Keys.onRightPressed: results.pan_by(0.1)
                        Keys.onEscapePressed: results.reset_window()
                        Keys.onPressed: event => {
                            if (event.key === Qt.Key_Plus || event.key === Qt.Key_Equal)
                                results.zoom_at(0.5, 0.8)
                            else if (event.key === Qt.Key_Minus)
                                results.zoom_at(0.5, 1.25)
                            else return
                            event.accepted = true
                        }

                        // Snapshot the bounded LOD once per viewport. Accessing
                        // a QVariantList property in a loop crosses into Python.
                        property var snapshot: page.snapshot()
                        readonly property var times: snapshot.times
                        readonly property var values: snapshot.values
                        readonly property int hovered: page.hoverIndex
                        function nearest(time) {
                            let lo = 0, hi = times.length
                            while (lo < hi) {
                                const mid = (lo + hi) >> 1
                                if (times[mid] < time) lo = mid + 1
                                else hi = mid
                            }
                            if (lo === 0) return 0
                            return lo === times.length || time - times[lo - 1] <= times[lo] - time ? lo - 1 : lo
                        }
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.topMargin: 34
                        anchors.bottom: parent.bottom
                        anchors.bottomMargin: 6

                        // Map the hovered sample to plot coordinates (same
                        // geometry as the Canvas paint: left 48, right 10).
                        function hoverX() {
                            const left = 48, right = 10;
                            const plotW = chartArea.width - left - right;
                            if (plotW <= 0 || page.hoverIndex < 0
                                    || page.hoverIndex >= chartArea.times.length)
                                return left;
                            const value = chartArea.times[page.hoverIndex];
                            const span = Math.max(1e-9, results.window_end - results.window_start);
                            const offset = (value - results.window_start) / span * plotW;
                            return left + Math.max(0, Math.min(plotW, offset));
                        }

                        Canvas {
                            id: chart
                            objectName: "bChartCanvas"
                            anchors.fill: parent
                            onPaint: {
                                const ctx = getContext("2d");
                                ctx.reset ? ctx.reset() : ctx.clearRect(0, 0, width, height);
                                const xs = chartArea.times;
                                const ys = chartArea.values;
                                if (!xs.length)
                                    return;
                                const left = 48, right = 10, top = 8, bottom = 24;
                                const plotW = width - left - right;
                                const plotH = height - top - bottom;
                                const xmin = results.window_start;
                                const xmax = results.window_end;
                                const ymax = results.ymax > 0 ? results.ymax : 1;
                                const px = (x) => left + (x - xmin) / (xmax - xmin) * plotW;
                                const py = (y) => top + plotH - (y / ymax) * plotH;

                                ctx.strokeStyle = page.c.border;
                                ctx.lineWidth = 1;
                                ctx.font = "10px " + page.mono;
                                ctx.fillStyle = page.c.sub;
                                for (let i = 0; i <= 4; i += 1) {
                                    const y = top + plotH * i / 4;
                                    ctx.beginPath();
                                    ctx.moveTo(left, y);
                                    ctx.lineTo(left + plotW, y);
                                    ctx.stroke();
                                    const value = ymax * (1 - i / 4);
                                    ctx.fillText(value.toFixed(1) + " ms", 2, y + 3);
                                }
                                for (let i = 0; i <= 4; i += 1) {
                                    const x = left + plotW * i / 4;
                                    ctx.beginPath();
                                    ctx.moveTo(x, top);
                                    ctx.lineTo(x, top + plotH);
                                    ctx.stroke();
                                    const seconds = xmin + (xmax - xmin) * i / 4;
                                    const label = Number(seconds).toFixed(1) + "s";
                                    ctx.fillText(label, Math.min(width - ctx.measureText(label).width - 2, Math.max(left, x - 8)), height - 6);
                                }

                                ctx.strokeStyle = page.c.accentText;
                                ctx.lineWidth = 1.4;
                                ctx.lineJoin = "round";
                                ctx.beginPath();
                                for (let index = 0; index < xs.length; index += 1) {
                                    if (index === 0)
                                        ctx.moveTo(px(xs[index]), py(ys[index]));
                                    else
                                        ctx.lineTo(px(xs[index]), py(ys[index]));
                                }
                                ctx.stroke();

                                if (xs.length === 1) {
                                    ctx.fillStyle = page.c.accentText
                                    ctx.fillRect(px(xs[0]) - 2, py(ys[0]) - 2, 4, 4)
                                }
                                ctx.fillStyle = page.c.warn;
                                const spikes = chartArea.snapshot.spikes;
                                const spikeValues = chartArea.snapshot.spikeValues;
                                for (let index = 0; index < spikes.length; index += 1) {
                                    ctx.beginPath();
                                    ctx.arc(px(spikes[index]), py(spikeValues[index]), 3, 0, Math.PI * 2);
                                    ctx.fill();
                                }
                            }
                            Connections {
                                target: results
                                function onChartChanged() {
                                    page.hoverIndex = -1
                                    chartArea.snapshot = page.snapshot()
                                    chart.requestPaint()
                                }
                            }
                            Connections {
                                target: settings
                                function onColorsChanged() { chart.requestPaint() }
                            }
                            onWidthChanged: requestPaint()
                            onHeightChanged: requestPaint()
                        }

                        MouseArea {
                            id: chartMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            onPressed: chartArea.forceActiveFocus(Qt.MouseFocusReason)
                            onPositionChanged: mouse => {
                                if (width <= 58 || !chartArea.times.length) return
                                const fraction = Math.max(0, Math.min(1, (mouse.x - 48) / (width - 58)))
                                const time = results.window_start + fraction * (results.window_end - results.window_start)
                                page.hoverIndex = chartArea.nearest(time)
                            }
                            onExited: page.hoverIndex = -1
                            onWheel: wheel => {
                                const steps = wheel.angleDelta.y / 120 || wheel.pixelDelta.y / 40
                                if (steps && width > 58)
                                    results.zoom_at((wheel.x - 48) / (width - 58), Math.pow(0.8, steps))
                            }
                            onDoubleClicked: results.reset_window()
                        }

                        Rectangle {
                            anchors.fill: parent
                            color: "transparent"
                            visible: chartArea.activeFocus
                            border.color: page.c.accentText
                        }
                        Text {
                            anchors.centerIn: parent
                            visible: !results.has_points
                            text: page.t["chart.empty"]
                            color: page.c.sub
                            font.pixelSize: 12
                        }

                        // Hover crosshair as a lightweight item: repainting the
                        // whole Canvas on every mouse move was too heavy on
                        // high-DPI screens.
                        Rectangle {
                            visible: page.hoverIndex >= 0
                                     && page.hoverIndex < chartArea.times.length
                            x: chartArea.hoverX()
                            y: 8
                            width: 1
                            height: chartArea.height - 8 - 24
                            color: page.c.text
                            opacity: 0.4
                        }

                        Rectangle {
                            visible: page.hoverIndex >= 0
                            x: Math.min(chartArea.width - width - 8,
                                        Math.max(8, chartArea.hoverX() - width / 2))
                            y: 8
                            width: 96
                            height: 42
                            radius: 4
                            color: page.c.surface
                            border.width: 1
                            border.color: page.c.border
                            Column {
                                anchors.centerIn: parent
                                spacing: 1
                                Text {
                                    text: page.hoverIndex >= 0 && page.hoverIndex < chartArea.times.length
                                          ? chartArea.times[page.hoverIndex].toFixed(2) + " s" : "—"
                                    color: page.c.sub
                                    font.family: page.mono
                                    font.pixelSize: 9
                                }
                                Text {
                                    text: page.hoverIndex >= 0 && page.hoverIndex < chartArea.values.length
                                          ? chartArea.values[page.hoverIndex].toFixed(2) + " ms" : "—"
                                    color: page.c.text
                                    font.family: page.mono
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                }
                            }
                        }
                    }
                }

                // Analysis sections
                Item {
                    width: parent.width
                    height: 1
                    Rectangle { anchors.fill: parent; color: page.c.border }
                }
                Text {
                    width: parent.width
                    topPadding: 14
                    bottomPadding: 8
                    visible: analysisBlock.hasEvidence || analysisBlock.hasLimitations
                    text: page.t["results.analysis"]
                    color: page.c.text
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                }
                // The verdict text and the three lists change after the page is
                // built. A Column only positions the children it laid out
                // during its last pass, so list items that appeared later kept
                // y == 0 and printed on top of the title (and of each other).
                // This block chains every y from the previous height instead,
                // which is recomputed by the bindings themselves.
                Item {
                    id: analysisBlock
                    width: parent.width
                    readonly property bool hasEvidence: results.evidence.length > 0
                    readonly property bool hasLimitations: results.limitations.length > 0
                    height: (hasLimitations ? limitsText.y + limitsText.height
                             : hasEvidence ? evidenceText.y + evidenceText.height : 0) + 16

                    Text {
                        id: evidenceHeading
                        width: parent.width
                        visible: analysisBlock.hasEvidence
                        text: page.t["details.evidence"]
                        color: page.c.sub
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                    }
                    Text {
                        id: evidenceText
                        width: parent.width
                        y: evidenceHeading.y + evidenceHeading.height + 3
                        visible: analysisBlock.hasEvidence
                        textFormat: Text.PlainText
                        lineHeight: 1.25
                        font.pixelSize: 12
                        text: page.bulletLines(results.evidence, "·  ")
                        color: page.c.text
                        wrapMode: Text.Wrap
                    }
                    Text {
                        id: limitsHeading
                        width: parent.width
                        y: analysisBlock.hasEvidence ? evidenceText.y + evidenceText.height + 14 : 0
                        visible: analysisBlock.hasLimitations
                        text: page.t["details.caveats"]
                        color: page.c.sub
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                    }
                    Text {
                        id: limitsText
                        width: parent.width
                        y: limitsHeading.y + limitsHeading.height + 3
                        visible: analysisBlock.hasLimitations
                        textFormat: Text.PlainText
                        lineHeight: 1.25
                        font.pixelSize: 12
                        text: page.bulletLines(results.limitations, "·  ")
                        color: page.c.sub
                        wrapMode: Text.Wrap
                    }
                }
            }
        }

        // ---- Inspector ----------------------------------------------------
        Flickable {
            boundsBehavior: Flickable.StopAtBounds
            width: page.inspectorWidth
            ScrollBar.vertical: ScrollBar { policy: size < 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
            height: parent.height
            // 16 top + the content + 16 bottom: the last action button must not
            // sit flush against the panel edge when the content is scrolled.
            contentHeight: inspector.height + 32
            clip: true
            Rectangle {
                anchors.fill: parent
                color: page.c.surface
                radius: 4
                border.width: 1
                border.color: page.c.border
                z: -1
            }
            Column {
                id: inspector
                width: parent.width - 32
                x: 16
                y: 16
                spacing: 10

                Text {
                    visible: results.recommendations.length > 0
                    text: page.t["details.next"]
                    color: page.c.accentText
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                }
                Text {
                    width: parent.width
                    visible: results.recommendations.length > 0
                    text: page.bulletLines(results.recommendations, "•  ")
                    textFormat: Text.PlainText
                    color: page.c.text
                    font.pixelSize: 12
                    lineHeight: 1.2
                    wrapMode: Text.Wrap
                }
                BButton {
                    width: parent.width
                    implicitHeight: 38
                    visible: results.canSaveRun || results.savedRun || page.savingRun
                    label: results.savedRun ? page.t["saved"] : page.savingRun ? page.t["status.saving"] : page.t["save"]
                    enabled: results.canSaveRun
                    onClicked: results.save_run()
                }
                Text {
                    width: parent.width
                    visible: page.saveNote !== ""
                    text: page.saveNote
                    textFormat: Text.PlainText
                    color: page.c.error
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
                BButton {
                    width: parent.width
                    implicitHeight: 38
                    primary: !results.canSaveRun && !page.savingRun
                    label: page.controls && page.controls.candidateState === "unsupported" ? page.t["results.back"] : page.t["newMeasurement"]
                    onClicked: page.newMeasurementRequested()
                }
                BButton {
                    width: parent.width
                    implicitHeight: 34
                    primary: false
                    label: page.t[page.copyStatus || "ai.copy"]
                    enabled: results.canCopyAiPrompt
                    onClicked: {
                        page.copyStatus = results.copyAiPrompt() ? "ai.copied" : "ai.failed"
                        aiTimer.restart()
                    }
                }
                BButton {
                    objectName: "bSavePrompt"
                    visible: page.controls !== null
                    width: parent.width
                    implicitHeight: 34
                    primary: false
                    label: page.promptState === "saving" ? page.t["status.saving"] : page.t["ai.save"]
                    enabled: results.canCopyAiPrompt && page.promptState !== "saving"
                    onClicked: {
                        promptDialog.active = true;
                        (promptDialog.item as FileDialog).open()
                    }
                }
                Text {
                    visible: page.promptState === "error" || page.promptState === "saved"
                    text: page.t[page.promptState === "saved" ? "ai.saved" : "ai.saveError"]
                    color: page.promptState === "saved" ? page.c.ok : page.c.error
                    font.pixelSize: 12
                }
                Rectangle { width: parent.width; height: 1; color: page.c.border }
                Text { text: page.t["results.session"]; color: page.c.sub; font.pixelSize: 11; font.weight: Font.DemiBold; font.letterSpacing: 1 }
                Text {
                    textFormat: Text.PlainText
                    text: results.source
                    color: page.c.text
                    font.pixelSize: 12
                    font.family: page.mono
                    elide: Text.ElideRight
                    width: parent.width
                }
                Text {
                    width: parent.width
                    visible: results.sessionFile !== "" && results.sessionFile !== results.source
                    textFormat: Text.PlainText
                    text: results.sessionFile
                    color: page.c.sub
                    font.pixelSize: 11
                    font.family: page.mono
                    elide: Text.ElideMiddle
                }
                Flow {
                    width: parent.width
                    spacing: 12
                    Text { text: page.t["results.duration"] + " " + results.durationText; color: page.c.sub; font.pixelSize: 11 }
                    Text { text: page.t["results.samples"] + " " + results.sampleCount; color: page.c.sub; font.pixelSize: 11; font.family: page.mono }
                }
                Text {
                    width: parent.width
                    visible: results.sessionId !== ""
                    text: page.t["results.sessionId"] + ": " + results.sessionId
                    color: page.c.sub
                    font.pixelSize: 11
                    font.family: page.mono
                    elide: Text.ElideRight
                }
                Rectangle { width: parent.width; height: 1; color: page.c.border }

                Text { text: page.t["results.environment"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                Text {
                    width: parent.width
                    visible: !results.environmentChecked
                    text: page.t["env.notCollected"]
                    color: page.c.sub
                    font.pixelSize: 11
                    wrapMode: Text.Wrap
                }
                Text {
                    width: parent.width
                    visible: results.environmentChecked && results.environmentFindings.length === 0
                    text: page.t["env.none"]
                    color: page.c.sub
                    font.pixelSize: 11
                    wrapMode: Text.Wrap
                }
                Repeater {
                    model: results.environmentFindings
                    delegate: Column {
                        width: parent.width
                        spacing: 2
                        Row {
                            width: parent.width
                            spacing: 6
                            Rectangle { width: 6; height: 6; radius: 3; color: page.severityColor(modelData.severity); anchors.verticalCenter: parent.verticalCenter }
                            Text { textFormat: Text.PlainText; text: modelData.title; color: page.severityColor(modelData.severity); font.pixelSize: 11; font.weight: Font.DemiBold; width: parent.width - 20; wrapMode: Text.Wrap }
                        }
                        Text { width: parent.width; textFormat: Text.PlainText; text: modelData.detail; color: page.c.text; font.pixelSize: 11; wrapMode: Text.Wrap }
                        Text { width: parent.width; textFormat: Text.PlainText; text: modelData.recommendation; color: page.c.sub; font.pixelSize: 11; wrapMode: Text.Wrap }
                        Rectangle { width: parent.width; height: 1; color: page.c.border }
                    }
                }
                Text {
                    width: parent.width
                    visible: results.note !== ""
                    textFormat: Text.PlainText
                    text: results.note
                    color: page.c.sub
                    font.pixelSize: 11
                    wrapMode: Text.Wrap
                }
                Text {
                    width: parent.width
                    visible: results.sessionNote !== ""
                    textFormat: Text.PlainText
                    text: results.sessionNote
                    color: page.c.sub
                    font.pixelSize: 11
                    wrapMode: Text.Wrap
                }

                Rectangle { width: parent.width; height: 1; color: page.c.border }
                BButton {
                    width: parent.width
                    implicitHeight: 34
                    primary: false
                    label: page.t["select.edit"]
                    onClicked: page.settingsRequested()
                }
            }
        }
    }

    Column {
        objectName: "bResultEmpty"
        anchors.centerIn: parent
        width: Math.min(480, page.width - 48)
        visible: !results.ready && !results.busy
        spacing: 16
        Text {
            text: page.t[results.status ? "status.failed" : "results.empty"]
            color: results.status ? page.c.error : page.c.text
            font.pixelSize: 20
            font.weight: Font.DemiBold
        }
        Text {
            width: parent.width
            text: results.note || page.t["nav.resultsDisabled"]
            textFormat: Text.PlainText
            color: page.c.sub
            font.pixelSize: 13
            wrapMode: Text.Wrap
            maximumLineCount: 10
            elide: Text.ElideRight
        }
        BButton { label: page.t["results.back"]; onClicked: page.newMeasurementRequested() }
    }

    // Loading overlay: parsing/analysis run on worker threads; the window
    // stays responsive while this spinner shows.
    Rectangle {
        objectName: "resultsLoadingOverlay"
        anchors.fill: parent
        visible: results.busy
        color: page.c.bg

        Column {
            anchors.centerIn: parent
            spacing: 12

            BSpinner {
                objectName: "resultsLoadingSpinner"
                anchors.horizontalCenter: parent.horizontalCenter
                size: 28
                arcColor: page.c.accent
            }

            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: page.t["loading"]
                color: page.c.sub
                font.pixelSize: 12
            }
        }
    }
}
