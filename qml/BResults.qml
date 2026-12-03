import QtQuick
import QtQuick.Controls

// Result workbench: session line, KPI strip, frame-time chart, analysis, inspector.
Item {
    id: page

    anchors.fill: parent
    signal newMeasurementRequested()
    signal settingsRequested()

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    readonly property string mono: Qt.platform.os === "windows" ? "Consolas" : "DejaVu Sans Mono"
    // Slightly wider than before so a capture label and its file name fit.
    readonly property int inspectorWidth: 360
    property bool aiCopied: false
    property int hoverIndex: -1

    Timer {
        id: aiTimer
        interval: 2000
        onTriggered: page.aiCopied = false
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
            return "#C98A2E";
        return page.c.sub;
    }

    Row {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 16

        Flickable {
            id: reportScroll
            width: parent.width - page.inspectorWidth - 16
            height: parent.height
            contentHeight: report.height
            clip: true
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            Column {
                id: report
                width: parent.width
                spacing: 0

                // Session line
                Item {
                    width: parent.width
                    // Long verdicts wrap; the line grows instead of spilling
                    // over the KPI strip below.
                    height: Math.max(64, sessionColumn.height + 20)
                    Column {
                        id: sessionColumn
                        anchors.left: parent.left
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 3
                        Text {
                            text: results.title || page.t["result.verdict"]
                            color: page.c.text
                            font.pixelSize: 20
                            font.weight: Font.DemiBold
                        }
                        Text {
                            text: results.subtitle
                            color: page.c.sub
                            font.pixelSize: 12
                            width: report.width - 160
                            wrapMode: Text.Wrap
                        }
                    }
                    Rectangle {
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        width: confidenceText.width + 16
                        height: 22
                        radius: 4
                        color: page.c.accentSoft
                        Text {
                            id: confidenceText
                            anchors.centerIn: parent
                            text: page.t["confidence.prefix"] + results.confidence
                            color: page.c.accentText
                            font.pixelSize: 10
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
                    height: columnCount === 4 ? 88 : 148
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
                            height: kpiStrip.columnCount === 4 ? 88 : 74
                            x: column * width
                            y: row * height
                            Text {
                                x: 16
                                y: 18
                                text: modelData.label
                                color: page.c.sub
                                font.pixelSize: 10
                                font.weight: Font.DemiBold
                                font.letterSpacing: 0.6
                            }
                            Text {
                                x: 16
                                y: parent.height === 88 ? 36 : 40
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
                    height: 300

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
                            font.pixelSize: 10
                            elide: Text.ElideRight
                        }
                    }

                    Item {
                        id: chartArea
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
                                    || page.hoverIndex >= results.xs.length)
                                return left;
                            const value = results.xs[page.hoverIndex];
                            const span = Math.max(1e-9, results.window_end - results.window_start);
                            const offset = (value - results.window_start) / span * plotW;
                            return left + Math.max(0, Math.min(plotW, offset));
                        }

                        Canvas {
                            id: chart
                            anchors.fill: parent
                            onPaint: {
                                const ctx = getContext("2d");
                                ctx.reset ? ctx.reset() : ctx.clearRect(0, 0, width, height);
                                const xs = results.xs;
                                const ys = results.ys;
                                if (xs.length < 2)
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
                                    const label = seconds.toFixed(1) + "s";
                                    ctx.fillText(label, Math.min(left + plotW - 16, Math.max(left, x - 8)), height - 6);
                                }

                                ctx.strokeStyle = page.c.accent;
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

                                ctx.fillStyle = page.c.error;
                                const spikes = results.spikes_x;
                                const spikeValues = results.spikes_y;
                                for (let index = 0; index < spikes.length; index += 1) {
                                    ctx.beginPath();
                                    ctx.arc(px(spikes[index]), py(spikeValues[index]), 3, 0, Math.PI * 2);
                                    ctx.fill();
                                }
                            }
                            Connections {
                                target: results
                                function onChartChanged() { chart.requestPaint() }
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
                            onPositionChanged: {
                                const left = 48, right = 10;
                                const plotW = width - left - right;
                                if (plotW <= 0 || results.xs.length < 2)
                                    return;
                                const xmin = results.window_start;
                                const xmax = results.window_end;
                                const x = xmin + Math.max(0, Math.min(1, (mouseX - left) / plotW)) * (xmax - xmin);
                                let best = 0, bestDist = Infinity;
                                for (let index = 0; index < results.xs.length; index += 1) {
                                    const dist = Math.abs(results.xs[index] - x);
                                    if (dist < bestDist) { bestDist = dist; best = index; }
                                }
                                if (page.hoverIndex !== best) {
                                    page.hoverIndex = best;
                                }
                            }
                            onExited: { page.hoverIndex = -1; }
                            onWheel: {
                                if (results.xs.length < 2)
                                    return;
                                const left = 48, right = 10;
                                const plotW = width - left - right;
                                const fraction = Math.max(0, Math.min(1, (wheel.x - left) / plotW));
                                results.zoom_at(fraction, wheel.angleDelta.y > 0 ? 0.7 : 1.4);
                            }
                            onDoubleClicked: results.reset_window()
                        }

                        // Hover crosshair as a lightweight item: repainting the
                        // whole Canvas on every mouse move was too heavy on
                        // high-DPI screens.
                        Rectangle {
                            visible: page.hoverIndex >= 0
                                     && page.hoverIndex < results.xs.length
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
                                        Math.max(8, (page.hoverIndex / Math.max(1, results.xs.length - 1)) * chartArea.width - 40))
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
                                    text: page.hoverIndex >= 0 && page.hoverIndex < results.xs.length
                                          ? results.xs[page.hoverIndex].toFixed(2) + " s" : "—"
                                    color: page.c.sub
                                    font.family: page.mono
                                    font.pixelSize: 9
                                }
                                Text {
                                    text: page.hoverIndex >= 0 && page.hoverIndex < results.ys.length
                                          ? results.ys[page.hoverIndex].toFixed(2) + " ms" : "—"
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
                    readonly property bool hasRecommendations: results.recommendations.length > 0
                    height: (hasRecommendations
                             ? recommendations.y + recommendations.height
                             : recommendationsHeading.y + recommendationsHeading.height) + 16

                    Text {
                        id: summaryText
                        width: parent.width
                        text: results.subtitle
                        color: page.c.text
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                    Text {
                        id: evidenceHeading
                        width: parent.width
                        y: summaryText.y + summaryText.height + 12
                        text: page.t["details.evidence"]
                        color: page.c.sub
                        font.pixelSize: 10
                        font.weight: Font.DemiBold
                    }
                    Text {
                        id: evidenceText
                        width: parent.width
                        y: evidenceHeading.y + evidenceHeading.height + 3
                        visible: analysisBlock.hasEvidence
                        text: page.bulletLines(results.evidence, "·  ")
                        color: page.c.text
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }
                    Text {
                        id: limitsHeading
                        width: parent.width
                        y: (analysisBlock.hasEvidence
                            ? evidenceText.y + evidenceText.height
                            : evidenceHeading.y + evidenceHeading.height) + 12
                        visible: analysisBlock.hasLimitations
                        text: page.t["details.caveats"]
                        color: page.c.sub
                        font.pixelSize: 10
                        font.weight: Font.DemiBold
                    }
                    Text {
                        id: limitsText
                        width: parent.width
                        y: limitsHeading.y + limitsHeading.height + 3
                        visible: analysisBlock.hasLimitations
                        text: page.bulletLines(results.limitations, "·  ")
                        color: page.c.sub
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }
                    Text {
                        id: recommendationsHeading
                        width: parent.width
                        y: (analysisBlock.hasLimitations
                            ? limitsText.y + limitsText.height
                            : limitsHeading.y + limitsHeading.height) + 12
                        text: page.t["details.next"]
                        color: page.c.sub
                        font.pixelSize: 10
                        font.weight: Font.DemiBold
                    }
                    Text {
                        id: recommendations
                        width: parent.width
                        y: recommendationsHeading.y + recommendationsHeading.height + 3
                        visible: analysisBlock.hasRecommendations
                        text: page.bulletLines(results.recommendations, "→  ")
                        color: page.c.text
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }
                }
            }
        }

        // ---- Inspector ----------------------------------------------------
        Flickable {
            width: page.inspectorWidth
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
                width: parent.width
                anchors.margins: 16
                x: 16
                y: 16
                spacing: 10

                Text { text: page.t["results.session"]; color: page.c.sub; font.pixelSize: 10; font.weight: Font.DemiBold; font.letterSpacing: 1 }
                // "r5apex_dx12.exe · 2026-08-22 21:45" instead of the raw
                // pmcap-…csv name; the file name follows when it adds detail.
                Text {
                    text: results.source
                    color: page.c.text
                    font.pixelSize: 12
                    font.family: page.mono
                    elide: Text.ElideRight
                    width: parent.width - 32
                }
                Text {
                    width: parent.width - 32
                    visible: results.sessionFile !== "" && results.sessionFile !== results.source
                    text: results.sessionFile
                    color: page.c.sub
                    font.pixelSize: 9
                    font.family: page.mono
                    elide: Text.ElideMiddle
                }
                Row {
                    spacing: 16
                    Text { text: page.t["results.duration"] + " " + results.durationText; color: page.c.sub; font.pixelSize: 10 }
                    Text { text: page.t["results.samples"] + " " + results.sampleCount; color: page.c.sub; font.pixelSize: 10; font.family: page.mono }
                }
                Text {
                    width: parent.width - 32
                    visible: results.sessionId !== ""
                    text: page.t["results.sessionId"] + ": " + results.sessionId
                    color: page.c.sub
                    font.pixelSize: 9
                    font.family: page.mono
                    elide: Text.ElideRight
                }
                Rectangle { width: parent.width - 32; height: 1; color: page.c.border }

                Text { text: page.t["results.environment"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                Text {
                    width: parent.width - 32
                    visible: !results.environmentChecked
                    text: page.t["env.notCollected"]
                    color: page.c.sub
                    font.pixelSize: 10
                    wrapMode: Text.Wrap
                }
                Text {
                    width: parent.width - 32
                    visible: results.environmentChecked && results.environmentFindings.length === 0
                    text: page.t["env.none"]
                    color: page.c.sub
                    font.pixelSize: 10
                    wrapMode: Text.Wrap
                }
                Repeater {
                    model: results.environmentFindings
                    delegate: Column {
                        width: parent.width - 32
                        spacing: 2
                        Row {
                            spacing: 6
                            Rectangle { width: 6; height: 6; radius: 3; color: page.severityColor(modelData.severity); anchors.verticalCenter: parent.verticalCenter }
                            Text { text: modelData.title; color: page.severityColor(modelData.severity); font.pixelSize: 11; font.weight: Font.DemiBold; width: parent.width - 20; wrapMode: Text.Wrap }
                        }
                        Text { width: parent.width; text: modelData.detail; color: page.c.text; font.pixelSize: 10; wrapMode: Text.Wrap }
                        Text { width: parent.width; text: modelData.recommendation; color: page.c.sub; font.pixelSize: 10; wrapMode: Text.Wrap }
                        Rectangle { width: parent.width; height: 1; color: page.c.border }
                    }
                }
                Text {
                    width: parent.width - 32
                    visible: results.note !== ""
                    text: results.note
                    color: page.c.sub
                    font.pixelSize: 10
                    wrapMode: Text.Wrap
                }
                Text {
                    width: parent.width - 32
                    visible: results.sessionNote !== ""
                    text: results.sessionNote
                    color: page.c.sub
                    font.pixelSize: 10
                    wrapMode: Text.Wrap
                }

                Rectangle { width: parent.width - 32; height: 1; color: page.c.border }
                Text { text: page.t["results.actions"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                BButton {
                    width: parent.width - 32
                    implicitHeight: 34
                    label: results.savedRun ? page.t["saved"] : page.t["save"]
                    enabled: results.canSaveRun
                    onClicked: results.save_run()
                }
                BButton {
                    width: parent.width - 32
                    implicitHeight: 34
                    primary: false
                    label: page.aiCopied ? page.t["ai.copied"] : page.t["ai.copy"]
                    enabled: results.canCopyAiPrompt
                    onClicked: {
                        page.aiCopied = results.copyAiPrompt();
                        if (page.aiCopied)
                            aiTimer.restart();
                    }
                }
                BButton {
                    width: parent.width - 32
                    implicitHeight: 34
                    primary: false
                    label: page.t["newMeasurement"]
                    onClicked: page.newMeasurementRequested()
                }
                BButton {
                    width: parent.width - 32
                    implicitHeight: 30
                    primary: false
                    label: page.t["nav.settings"]
                    onClicked: page.settingsRequested()
                }
            }
        }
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
