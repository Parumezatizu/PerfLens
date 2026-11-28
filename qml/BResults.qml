import QtQuick

// B3: one report sheet with verdict, metrics, chart and actions.
Item {
    id: page

    anchors.fill: parent
    signal newMeasurement()

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    property bool aiCopied: false

    function severityColor(severity) {
        if (severity === "error")
            return page.c.error;
        if (severity === "warn")
            return "#B26A00";
        return page.c.sub;
    }

    Timer {
        id: aiTimer
        interval: 2000
        onTriggered: page.aiCopied = false
    }

    Flickable {
        anchors.fill: parent
        contentHeight: column.height + 64
        clip: true

        Column {
            id: column
            width: Math.min(1440, page.width - 64)
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: 24
            spacing: 16

            Rectangle {
                width: parent.width
                height: body.height + 56
                radius: 12
                color: page.c.surface
                border.width: 1
                border.color: page.c.border

                Column {
                    id: body
                    width: parent.width - 56
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.top: parent.top
                    anchors.topMargin: 28
                    spacing: 20

                    Item {
                        width: parent.width
                        height: Math.max(verdictColumn.height, chip.height)

                        Column {
                            id: verdictColumn
                            width: parent.width - chip.width - 16
                            spacing: 4
                            Text {
                                width: parent.width
                                text: results.ready ? results.title : page.t["loading"]
                                color: page.c.text
                                font.pixelSize: 20
                                font.weight: Font.Bold
                                wrapMode: Text.Wrap
                            }
                            Text {
                                width: parent.width
                                text: results.subtitle
                                color: page.c.sub
                                font.pixelSize: 12
                                wrapMode: Text.Wrap
                            }
                        }
                        Rectangle {
                            id: chip
                            anchors.right: parent.right
                            anchors.top: parent.top
                            visible: results.confidence !== ""
                            width: chipText.implicitWidth + 20
                            height: 24
                            radius: 12
                            color: page.c.accentSoft
                            Text {
                                id: chipText
                                anchors.centerIn: parent
                                text: page.t["confidence.prefix"] + results.confidence
                                color: page.c.accentText
                                font.pixelSize: 12
                                font.weight: Font.DemiBold
                            }
                        }
                    }

                    Rectangle {
                        width: parent.width
                        height: 1
                        color: page.c.border
                    }

                    Row {
                        width: parent.width
                        spacing: 0

                        Repeater {
                            model: [
                                { label: page.t["metric.avg"], value: results.average_fps },
                                { label: page.t["metric.low"], value: results.low1_fps },
                                { label: page.t["metric.p95"], value: results.p95_ms }
                            ]
                            delegate: Item {
                                width: parent.width / 3
                                height: 72
                                Text {
                                    anchors.left: parent.left
                                    anchors.leftMargin: index === 0 ? 0 : 24
                                    text: modelData.label
                                    color: page.c.sub
                                    font.pixelSize: 12
                                }
                                Text {
                                    anchors.left: parent.left
                                    anchors.leftMargin: index === 0 ? 0 : 24
                                    anchors.top: parent.top
                                    anchors.topMargin: 20
                                    text: modelData.value
                                    color: page.c.text
                                    font.pixelSize: 32
                                    font.weight: Font.DemiBold
                                }
                                Rectangle {
                                    visible: index > 0
                                    width: 1
                                    height: 56
                                    x: 0
                                    anchors.verticalCenter: parent.verticalCenter
                                    color: page.c.border
                                }
                            }
                        }
                    }

                    Rectangle {
                        width: parent.width
                        height: 1
                        color: page.c.border
                    }

                    Canvas {
                        id: chart
                        width: parent.width
                        height: 180
                        visible: results.ready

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

                        onPaint: {
                            const ctx = getContext("2d");
                            ctx.clearRect(0, 0, width, height);
                            const xs = results.xs;
                            const ys = results.ys;
                            if (xs.length < 2)
                                return;
                            const xmin = results.window_start;
                            const xmax = results.window_end;
                            const ymax = results.ymax > 0 ? results.ymax : 1;
                            const px = (x) => (x - xmin) / (xmax - xmin) * (width - 8) + 4;
                            const py = (y) => height - 12 - (y / ymax) * (height - 24);
                            ctx.strokeStyle = page.c.accent;
                            ctx.lineWidth = 2;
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
                                ctx.arc(px(spikes[index]), py(spikeValues[index]), 4, 0, Math.PI * 2);
                                ctx.fill();
                            }
                        }
                    }

                    Item {
                        width: parent.width
                        height: 18
                        Text {
                            anchors.left: parent.left
                            text: results.start_label
                            color: page.c.sub
                            font.pixelSize: 12
                        }
                        Text {
                            anchors.right: parent.right
                            text: results.end_label
                            color: page.c.sub
                            font.pixelSize: 12
                        }
                    }

                    Rectangle {
                        width: parent.width
                        height: 1
                        color: page.c.border
                    }

                    // ---- Environment report -----------------------------------
                    Column {
                        width: parent.width
                        spacing: 8
                        visible: results.environmentChecked

                        Text {
                            text: page.t["env.title"]
                            color: page.c.text
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                        }
                        Text {
                            visible: results.environmentFindings.length === 0
                            text: page.t["env.none"]
                            color: page.c.sub
                            font.pixelSize: 12
                            width: parent.width
                            wrapMode: Text.Wrap
                        }
                        Repeater {
                            model: results.environmentFindings
                            delegate: Rectangle {
                                width: parent.width
                                height: envText.height + 24
                                radius: 6
                                color: page.c.surface
                                border.width: 1
                                border.color: page.c.border

                                Column {
                                    id: envText
                                    x: 12
                                    y: 12
                                    width: parent.width - 24
                                    spacing: 4

                                    Text {
                                        text: modelData.title
                                        color: page.severityColor(modelData.severity)
                                        font.pixelSize: 13
                                        font.weight: Font.DemiBold
                                        width: parent.width
                                        wrapMode: Text.Wrap
                                    }
                                    Text {
                                        text: modelData.detail
                                        color: page.c.text
                                        font.pixelSize: 12
                                        width: parent.width
                                        wrapMode: Text.Wrap
                                    }
                                    Text {
                                        text: modelData.recommendation
                                        color: page.c.sub
                                        font.pixelSize: 12
                                        width: parent.width
                                        wrapMode: Text.Wrap
                                    }
                                }
                            }
                        }
                    }

                    BButton {
                        width: parent.width
                        implicitHeight: 44
                        label: results.savedRun ? page.t["saved"] : page.t["save"]
                        enabled: results.canSaveRun
                        onClicked: results.save_run()
                    }

                    Row {
                        width: parent.width
                        spacing: 16

                        BButton {
                            implicitWidth: 220
                            implicitHeight: 40
                            primary: false
                            label: page.aiCopied ? page.t["ai.copied"] : page.t["ai.copy"]
                            enabled: results.canCopyAiPrompt
                            onClicked: {
                                page.aiCopied = results.copyAiPrompt();
                                if (page.aiCopied)
                                    aiTimer.restart();
                            }
                        }
                        Text {
                            width: parent.width - 236
                            anchors.verticalCenter: parent.verticalCenter
                            text: page.t["ai.note"]
                            color: page.c.sub
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                        }
                    }

                    Row {
                        width: parent.width
                        spacing: 16

                        BButton {
                            implicitWidth: 180
                            implicitHeight: 40
                            primary: false
                            label: page.t["newMeasurement"]
                            onClicked: page.newMeasurement()
                        }
                        Text {
                            width: parent.width - 196
                            anchors.verticalCenter: parent.verticalCenter
                            text: results.sessionNote
                            color: page.c.sub
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                            visible: results.sessionNote !== ""
                        }
                    }
                }
            }

            Text {
                width: parent.width
                text: results.note
                color: page.c.error
                font.pixelSize: 12
                wrapMode: Text.Wrap
                visible: results.note !== ""
            }
        }
    }
}
