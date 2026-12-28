import QtQuick
import QtQuick.Layouts

// One place in the list on the left of the Files window: an icon, a name, and a small word on the right
Rectangle {
    id: it
    property string icon: ""
    property string label: ""
    property string tag: ""
    property bool on: false
    property bool dimmed: false
    property color iconColor: Theme.sub
    signal clicked()

    Layout.fillWidth: true
    implicitHeight: 32
    radius: Theme.radius
    color: on ? Theme.tint(0.26) : area.containsMouse ? Theme.line : "transparent"
    Behavior on color { ColorAnimation { duration: Theme.dur(120) } }

    RowLayout {
        anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
        spacing: 10
        T { text: it.icon; font.pixelSize: 16; color: it.dimmed ? Theme.dim : it.iconColor; Layout.preferredWidth: 18; horizontalAlignment: Text.AlignHCenter }
        T {
            Layout.fillWidth: true
            text: it.label
            color: it.on ? Theme.text : it.dimmed ? Theme.dim : Theme.sub
            elide: Text.ElideRight
        }
        T { visible: it.tag !== ""; text: it.tag; color: Theme.dim; font.pixelSize: 10 }
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: it.clicked()
    }
}
