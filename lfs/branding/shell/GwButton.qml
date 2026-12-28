import QtQuick

// A button of the gateway desktop
Rectangle {
    id: b
    property string label: ""
    property color tint: Theme.teal
    signal clicked()

    implicitWidth: txt.implicitWidth + 28
    implicitHeight: 30
    radius: Theme.radius
    color: area.pressed ? Qt.rgba(tint.r, tint.g, tint.b, 0.35) : area.containsMouse ? Theme.line : Theme.bgAlt
    border.color: area.containsMouse ? tint : Theme.edge
    border.width: 1
    Behavior on color { ColorAnimation { duration: Theme.dur(110) } }
    Behavior on border.color { ColorAnimation { duration: Theme.dur(110) } }

    T { id: txt; anchors.centerIn: parent; text: b.label }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: b.clicked()
    }
}
