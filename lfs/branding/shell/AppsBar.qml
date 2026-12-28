import QtQuick

// A progress bar. value: 0 to 1; busy: a moving piece (when the end is not known)
Rectangle {
    id: bar
    property real value: 0
    property bool busy: false
    property color tint: Theme.accent

    implicitHeight: 6
    radius: Theme.radius
    color: Theme.line
    clip: true

    Rectangle {
        visible: !bar.busy
        width: bar.width * Math.max(0, Math.min(1, bar.value))
        height: parent.height
        radius: Theme.radius
        color: bar.tint
        Behavior on width { NumberAnimation { duration: Theme.dur(220); easing.type: Easing.OutCubic } }
    }
    Rectangle {
        id: sweep
        visible: bar.busy
        width: bar.width * 0.3
        height: parent.height
        radius: Theme.radius
        color: bar.tint
        SequentialAnimation on x {
            running: bar.busy && bar.visible
            loops: Animation.Infinite
            NumberAnimation { from: -sweep.width; to: bar.width; duration: Theme.dur(1100) + 200; easing.type: Easing.InOutSine }
        }
    }
}
