import QtQuick
import QtQuick.Controls

Translate {
    id: motion
    required property Item target
    property int stagger: 0
    readonly property int fadeSlideDuration: 480
    readonly property bool enabled: target.ApplicationWindow.window?.animationsEnabled ?? false

    function updateEntrance() {
        sequence.stop()
        target.opacity = 1
        y = 0
        if (enabled && target.visible) {
            target.opacity = 0.75
            y = 5
            sequence.start()
        }
    }

    property Connections visibilityObserver: Connections {
        target: motion.target
        function onVisibleChanged() { motion.updateEntrance() }
    }
    Component.onCompleted: updateEntrance()
    onEnabledChanged: {
        if (!enabled) {
            sequence.stop()
            target.opacity = 1
            y = 0
        }
    }

    // Opacity and translation only: layout, focus, and input stay available.
    property SequentialAnimation entrance: SequentialAnimation {
        id: sequence
        PauseAnimation { duration: motion.stagger }
        ParallelAnimation {
            NumberAnimation {
                target: motion.target
                property: "opacity"
                to: 1
                duration: motion.fadeSlideDuration
                easing.type: Easing.OutCubic
            }
            NumberAnimation {
                target: motion
                property: "y"
                to: 0
                duration: motion.fadeSlideDuration
                easing.type: Easing.OutCubic
            }
        }
    }
}
