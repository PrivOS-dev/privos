import QtQuick
import QtQuick.Layouts

// A flat button of the Files window: an icon, a word, or both. `on` shows a switched-on toggle; kind "danger" is red.
Rectangle {
    id: b
    property string icon: ""
    property string label: ""
    property bool on: false
    property string kind: "normal"       // "normal" or "danger"
    signal clicked()

    implicitWidth: row.implicitWidth + 18
    implicitHeight: 30
    radius: Theme.radius
    opacity: enabled ? 1 : 0.35
    color: on ? Theme.tint(0.26) : area.pressed ? Theme.edge : area.containsMouse ? Theme.line : "transparent"
    Behavior on color { ColorAnimation { duration: Theme.dur(100) } }

    RowLayout {
        id: row
        anchors.centerIn: parent
        spacing: 6
        T {
            visible: b.icon !== ""
            text: b.icon
            font.pixelSize: 16
            color: b.kind === "danger" ? Theme.red : b.on ? Theme.text : Theme.sub
        }
        T {
            visible: b.label !== ""
            text: b.label
            color: b.kind === "danger" ? Theme.red : b.on ? Theme.text : Theme.sub
        }
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: b.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: if (b.enabled) b.clicked()
    }
}
