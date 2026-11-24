import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import PerfLens 1.0

// Frame-time chart card: gesture pan/zoom, soft area fill, and a compact
// legend. Reuses the registered FrameTimeChart item from qml_app.
PocketCard {
    id: card

    topPadding: 16
    bottomPadding: 12

    contentItem: ColumnLayout {
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            spacing: 10

            Text {
                text: "フレーム時間"
                color: uiColors.ink
                font.pixelSize: 17
                font.weight: Font.DemiBold
            }
            Item { Layout.fillWidth: true }

            RowLayout {
                spacing: 12
                RowLayout {
                    spacing: 5
                    Rectangle {
                        Layout.preferredWidth: 14
                        Layout.preferredHeight: 3
                        radius: 1.5
                        color: uiColors.accent
                    }
                    Text {
                        text: "フレーム"
                        color: uiColors.inkTertiary
                        font.pixelSize: 11
                    }
                }
                RowLayout {
                    spacing: 5
                    Rectangle {
                        Layout.preferredWidth: 6
                        Layout.preferredHeight: 6
                        radius: 3
                        color: uiColors.spike
                    }
                    Text {
                        text: "スタッター候補"
                        color: uiColors.inkTertiary
                        font.pixelSize: 11
                    }
                }
            }

            PocketButton {
                variant: "plain"
                text: "全体表示"
                onClicked: results.reset_window()
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: 206

            FrameTimeChart {
                id: chart
                objectName: "pocketFrameTimeChart"
                anchors.fill: parent
                activeFocusOnTab: true

                Accessible.role: Accessible.Graphic
                Accessible.name: "フレーム時間グラフ"
                Accessible.description: "ドラッグで移動、ホイールで拡大・縮小（Tabでフォーカス）"

                Keys.onPressed: event => {
                    if (event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))
                        return;
                    switch (event.key) {
                    case Qt.Key_Left: results.pan_by(-0.1); break;
                    case Qt.Key_Right: results.pan_by(0.1); break;
                    case Qt.Key_Plus:
                    case Qt.Key_Equal: results.zoom_at(0.5, 0.8); break;
                    case Qt.Key_Minus: results.zoom_at(0.5, 1.25); break;
                    default: return;
                    }
                    event.accepted = true;
                }

                function syncSeries() {
                    chart.set_series(results.xs, results.ys, results.spikes_x, results.spikes_y,
                                     results.window_start, results.window_end, results.ymax);
                }

                Component.onCompleted: {
                    chart.set_colors(uiColors);
                    chart.syncSeries();
                }

                Connections {
                    target: results
                    function onChartChanged() { chart.syncSeries() }
                }

                Text {
                    anchors.centerIn: parent
                    visible: !results.has_points
                    text: "表示範囲にフレームがありません"
                    color: uiColors.inkTertiary
                    font.pixelSize: 13
                }

                Rectangle {
                    anchors.fill: parent
                    radius: 10
                    color: "transparent"
                    border.width: 2
                    border.color: uiColors.accent
                    opacity: chart.activeFocus ? 0.4 : 0
                    visible: opacity > 0
                }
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
                        const delta = pendingPan;
                        pendingPan = 0;
                        results.pan_by(delta);
                    }
                }

                Timer {
                    id: panTimer
                    interval: 16
                    onTriggered: panArea.flushPan()
                }

                onPressed: mouse => {
                    chart.forceActiveFocus(Qt.MouseFocusReason);
                    lastX = mouse.x;
                }
                onPositionChanged: mouse => {
                    if (pressed && width > 1) {
                        pendingPan += (lastX - mouse.x) / (width - 1);
                        lastX = mouse.x;
                        if (!panTimer.running)
                            panTimer.start();
                    }
                }
                onReleased: {
                    panTimer.stop();
                    flushPan();
                }
                onCanceled: {
                    panTimer.stop();
                    pendingPan = 0;
                }
                onWheel: wheel => {
                    const steps = wheel.angleDelta.y / 120 || wheel.pixelDelta.y / 40;
                    if (steps !== 0 && width > 1) {
                        flushPan();
                        results.zoom_at(wheel.x / (width - 1), Math.pow(0.8, steps));
                        wheel.accepted = true;
                    } else {
                        wheel.accepted = false;
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true

            Text {
                text: results.start_label
                color: uiColors.inkTertiary
                font.pixelSize: 11
            }
            Item { Layout.fillWidth: true }
            Text {
                text: "最大 " + results.max_label
                color: uiColors.inkTertiary
                font.pixelSize: 11
            }
            Item { Layout.fillWidth: true }
            Text {
                text: results.end_label
                color: uiColors.inkTertiary
                font.pixelSize: 11
            }
        }
    }
}
