import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import PerfLens 1.0

UiSurface {
    id: panel
    readonly property color spikeColor: "#ff747e"
    bottomColor: "#111d30"
    topPadding: 8
    bottomPadding: 8
    Layout.minimumHeight: chartContent.Layout.minimumHeight + topPadding + bottomPadding

    component LegendKey: RowLayout {
        required property color swatch
        required property string text
        property bool dot: false
        spacing: 5
        Rectangle {
            color: parent.swatch
            Layout.preferredWidth: parent.dot ? 6 : 13
            Layout.preferredHeight: parent.dot ? 6 : 2
            radius: height / 2
        }
        Label {
            text: parent.text
            color: palette.placeholderText
            font.pixelSize: 12
        }
    }

    contentItem: ColumnLayout {
        id: chartContent
        spacing: 4
        RowLayout {
            spacing: 14
            Label {
                text: "フレーム時間"
                font.pixelSize: 16
                font.weight: Font.DemiBold
            }
            Item { Layout.fillWidth: true }
            LegendKey { text: "フレーム"; swatch: panel.palette.accent }
            LegendKey { text: "スタッター候補"; swatch: panel.spikeColor; dot: true }
            UiButton {
                text: "全体表示"
                onClicked: results.reset_window()
            }
        }
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: 2
            columnSpacing: 10
            rowSpacing: 3
            Item {
                Layout.fillHeight: true
                Layout.preferredWidth: Math.max(58, maxTick.implicitWidth)
                // Match the painter's inner plot, not the surrounding padding.
                Repeater {
                    model: 5
                    Label {
                        id: tick
                        required property int index
                        anchors.right: parent.right
                        visible: chart.height >= 92 || index % 2 === 0
                        y: chart.plotInset + (parent.height - 2 * chart.plotInset) * index / 4 - height / 2
                        text: index === 0 ? results.max_label
                                         : index === 4 ? "0" : (results.ymax * (4 - index) / 4).toFixed(1)
                        color: palette.placeholderText
                        font.pixelSize: 12
                    }
                }
                Label {
                    id: maxTick
                    visible: false
                    text: results.max_label
                    font.pixelSize: 12
                }
            }
            FrameTimeChart {
                id: chart
                objectName: "frameTimeChart"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 72
                activeFocusOnTab: true
                Accessible.role: Accessible.Graphic
                Accessible.name: "フレーム時間グラフ"
                Accessible.description: chartInstructions.text

                Keys.onPressed: event => {
                    if (event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))
                        return
                    switch (event.key) {
                    case Qt.Key_Left: results.pan_by(-0.1); break
                    case Qt.Key_Right: results.pan_by(0.1); break
                    case Qt.Key_Plus:
                    case Qt.Key_Equal: results.zoom_at(0.5, 0.8); break
                    case Qt.Key_Minus: results.zoom_at(0.5, 1.25); break
                    default: return
                    }
                    event.accepted = true
                }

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
                    color: palette.placeholderText
                    font.pixelSize: 14
                }
                Rectangle {
                    anchors.fill: parent
                    visible: chart.activeFocus
                    color: "transparent"
                    border.width: 2
                    border.color: panel.palette.accent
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
                    onPressed: mouse => {
                        chart.forceActiveFocus(Qt.MouseFocusReason)
                        lastX = mouse.x
                    }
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
                Layout.row: 1
                Layout.column: 1
                Layout.fillWidth: true
                Label { text: results.start_label; color: palette.placeholderText; font.pixelSize: 12 }
                Item { Layout.fillWidth: true }
                Label { text: results.end_label; color: palette.placeholderText; font.pixelSize: 12 }
            }
        }
        Label {
            id: chartInstructions
            Layout.topMargin: 2
            Layout.fillWidth: true
            text: "ドラッグ／← → で移動、ホイール／＋ － で拡大・縮小（Tabでグラフにフォーカス）"
            color: palette.placeholderText
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
    }
}
