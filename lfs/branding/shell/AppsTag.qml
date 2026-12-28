import QtQuick

// A small label with a rounded outline ("verified", "update", a count)
Rectangle {
    id: tag
    property string text: ""
    property color tint: Theme.soft
    property bool filled: false

    implicitWidth: lbl.implicitWidth + 14
    implicitHeight: 18
    radius: Theme.radius
    color: filled ? Qt.rgba(tint.r, tint.g, tint.b, 0.2) : "transparent"
    border.color: Qt.rgba(tint.r, tint.g, tint.b, 0.6)
    border.width: 1

    T { id: lbl; anchors.centerIn: parent; text: tag.text; color: tag.tint; font.pixelSize: 10 }
}
