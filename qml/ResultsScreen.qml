import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import PerfLens 1.0

Item {
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 12
        Label {
            text: "計測結果"
            color: "#e5edf9"
            font.pixelSize: 28
            font.bold: true
        }
        Label {
            visible: results.note !== ""
            text: results.note
            textFormat: Text.PlainText
            color: "#ff929a"
            font.pixelSize: 14
            wrapMode: Text.Wrap
            maximumLineCount: 3
            elide: Text.ElideRight
            Layout.fillWidth: true
        }
        Label {
            visible: !results.ready && !results.busy
            text: "「CSVを開く」で計測ファイルを選んでください。"
            color: "#93a9c7"
            font.pixelSize: 16
        }
        Label {
            visible: results.ready
            text: results.source + "  /  確信度: " + results.confidence
            textFormat: Text.PlainText
            color: "#93a9c7"
            font.pixelSize: 12
            elide: Text.ElideRight
            Layout.fillWidth: true
        }
        Label {
            visible: results.ready
            text: results.title
            textFormat: Text.PlainText
            color: "#e5edf9"
            font.pixelSize: 22
            font.bold: true
            elide: Text.ElideRight
            Layout.fillWidth: true
        }
        Label {
            visible: results.ready
            text: results.subtitle
            textFormat: Text.PlainText
            color: "#93a9c7"
            font.pixelSize: 14
            wrapMode: Text.Wrap
            maximumLineCount: 3
            elide: Text.ElideRight
            Layout.fillWidth: true
        }
        RowLayout {
            visible: results.ready
            Layout.fillWidth: true
            spacing: 12
            Repeater {
                model: [
                    { label: "平均FPS", value: results.average_fps },
                    { label: "1% Low", value: results.low1_fps },
                    { label: "95%フレーム時間", value: results.p95_ms }
                ]
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredHeight: 68
                    color: "#16233b"
                    radius: 8
                    Column {
                        anchors.centerIn: parent
                        Label { text: modelData.label; color: "#93a9c7"; font.pixelSize: 12 }
                        Label {
                            text: modelData.value
                            color: "#e5edf9"
                            font.pixelSize: 22
                            font.bold: true
                        }
                    }
                }
            }
        }
        RowLayout {
            visible: results.ready
            Layout.fillWidth: true
            Label {
                text: "フレーム時間"
                color: "#e5edf9"
                font.pixelSize: 16
                font.bold: true
            }
            Label { text: "● スタッター候補"; color: "#ff747e"; font.pixelSize: 12 }
            Item { Layout.fillWidth: true }
            Button {
                text: "全体表示"
                font.pixelSize: 14
                Layout.minimumHeight: 32
                onClicked: results.reset_window()
            }
        }
        Label {
            visible: results.ready
            text: results.max_label
            color: "#93a9c7"
            font.pixelSize: 12
        }
        FrameTimeChart {
            id: chart
            objectName: "frameTimeChart"
            visible: results.ready
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 40

            function syncSeries() {
                chart.set_series(results.xs, results.ys, results.spikes_x, results.spikes_y,
                                 results.window_start, results.window_end, results.ymax)
            }
            Component.onCompleted: syncSeries()
            Connections {
                target: results
                function onChartChanged() { chart.syncSeries() }
            }
            Label {
                anchors.centerIn: parent
                visible: !results.has_points
                text: "表示範囲にフレームがありません"
                color: "#93a9c7"
                font.pixelSize: 14
            }
            MouseArea {
                id: panArea
                anchors.fill: parent
                preventStealing: true
                cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                property real lastX: 0
                property real pendingPan: 0

                function flushPan() {
                    if (pendingPan !== 0) {
                        const delta = pendingPan
                        pendingPan = 0
                        results.pan_by(delta)
                    }
                }
                Timer {
                    id: panTimer
                    interval: 16
                    onTriggered: panArea.flushPan()
                }
                onPressed: mouse => lastX = mouse.x
                onPositionChanged: mouse => {
                    if (pressed && width > 1) {
                        pendingPan += (lastX - mouse.x) / (width - 1)
                        lastX = mouse.x
                        // Combine move events rather than rebuilding the
                        // same polyline several times per frame.
                        if (!panTimer.running)
                            panTimer.start()
                    }
                }
                onReleased: {
                    panTimer.stop()
                    flushPan()
                }
                onCanceled: {
                    panTimer.stop()
                    pendingPan = 0
                }
                onWheel: wheel => {
                    const steps = wheel.angleDelta.y / 120 || wheel.pixelDelta.y / 40
                    if (steps !== 0 && width > 1) {
                        flushPan()
                        results.zoom_at(wheel.x / (width - 1), Math.pow(0.8, steps))
                        wheel.accepted = true
                    } else {
                        wheel.accepted = false
                    }
                }
            }
        }
        RowLayout {
            visible: results.ready
            Layout.fillWidth: true
            Label { text: results.start_label; color: "#93a9c7"; font.pixelSize: 12 }
            Item { Layout.fillWidth: true }
            Label { text: results.end_label; color: "#93a9c7"; font.pixelSize: 12 }
        }
        Label {
            visible: results.ready
            text: "ドラッグで移動、ホイールで拡大・縮小"
            color: "#93a9c7"
            font.pixelSize: 12
        }
        Item { visible: !results.ready; Layout.fillHeight: true }
    }
}
