import QtQuick

// A row of buttons of which exactly one is chosen. options: [{ value: ..., label: "..." }, ...].
// It does not change itself: bind `current` to the setting and write the setting in onPicked.
Rectangle {
    id: ch
    property var options: []
    property var current: null
    property color tint: Theme.accent
    signal picked(var value)

    implicitHeight: 28
    implicitWidth: strip.implicitWidth + 4
    radius: Theme.radius
    color: Theme.bg
    border.color: Theme.edge
    border.width: 1

    Row {
        id: strip
        anchors { fill: parent; margins: 2 }
        Repeater {
            model: ch.options
            Rectangle {
                id: seg
                required property var modelData
                readonly property bool on: ch.current === modelData.value
                height: strip.height
                width: lab.implicitWidth + 24
                radius: Theme.radius
                color: on ? Qt.rgba(ch.tint.r, ch.tint.g, ch.tint.b, 0.30) : (area.containsMouse ? Theme.line : "transparent")
                Behavior on color { ColorAnimation { duration: Theme.dur(130) } }
                T {
                    id: lab
                    anchors.centerIn: parent
                    text: seg.modelData.label
                    color: seg.on ? Theme.text : Theme.sub
                    font.pixelSize: 12
                }
                MouseArea {
                    id: area
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: ch.picked(seg.modelData.value)
                }
            }
        }
    }
}
