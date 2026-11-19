import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Flickable {
    id: page
    clip: true
    contentWidth: width
    contentHeight: body.height + 48
    interactive: contentHeight > height
    flickableDirection: Flickable.VerticalFlick
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ScrollBar {}

    Connections {
        target: results
        function onBusyChanged() { page.contentY = 0 }
    }

    ColumnLayout {
        id: body
        x: 24
        y: 24
        width: Math.max(0, page.width - 48)
        height: Math.max(page.height - 48, Layout.minimumHeight)
        spacing: 10

        PageHeading {
            Layout.fillWidth: true
            section: "ANALYSIS"
            title: "計測結果"
        }
        Label {
            visible: !results.ready && results.target_name !== ""
            text: "対象: " + results.target_name
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            Layout.fillWidth: true
            Layout.minimumHeight: implicitHeight
        }
        Label {
            visible: results.note !== ""
            text: results.note
            textFormat: Text.PlainText
            color: "#ff929a"
            font.pixelSize: 14
            wrapMode: Text.Wrap
            Layout.fillWidth: true
            Layout.minimumHeight: implicitHeight
        }
        EmptyState {
            visible: !results.ready
            Layout.fillWidth: true
            title: results.busy ? "CSVを解析中…" : "計測データを開く"
            detail: results.busy ? "解析が終わると結果が表示されます。"
                                 : "「CSVを開く」で計測ファイルを選んでください。"
            actionText: results.busy ? "" : "サンプルで試す"
            onActionRequested: results.open_sample()
        }
        UiSurface {
            visible: results.ready
            Layout.fillWidth: true
            topPadding: 10
            bottomPadding: 10
            contentItem: ColumnLayout {
                spacing: 3
                RowLayout {
                    spacing: 12
                    Label {
                        text: results.title
                        textFormat: Text.PlainText
                        font.pixelSize: 20
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                    Label {
                        text: results.source + "  /  確信度: " + results.confidence
                        textFormat: Text.PlainText
                        color: palette.placeholderText
                        font.pixelSize: 12
                        elide: Text.ElideRight
                        Layout.maximumWidth: body.width * 0.42
                    }
                }
                Label {
                    text: results.subtitle
                    textFormat: Text.PlainText
                    color: palette.placeholderText
                    font.pixelSize: 14
                    wrapMode: Text.Wrap
                    maximumLineCount: 3
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
            }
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
                delegate: UiSurface {
                    id: metric
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    topPadding: 10
                    bottomPadding: 10
                    contentItem: ColumnLayout {
                        spacing: 2
                        Label {
                            Layout.fillWidth: true
                            text: metric.modelData.label
                            color: palette.placeholderText
                            font.pixelSize: 13
                            elide: Text.ElideRight
                        }
                        Label {
                            Layout.fillWidth: true
                            text: metric.modelData.value
                            font.pixelSize: 29
                            font.weight: Font.DemiBold
                            elide: Text.ElideRight
                        }
                    }
                }
            }
        }
        FrameChartPanel {
            visible: results.ready
            Layout.fillWidth: true
            Layout.fillHeight: true
        }
        Item { visible: !results.ready; Layout.fillHeight: true }
    }
}
