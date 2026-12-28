import QtQuick
import QtQuick.Layouts

// A choice from a longer list: the button shows the current value; a click opens the list right below it (it pushes the
// rest of the page down instead of floating over it). options: [{ value: ..., label: "..." }, ...].
// It does not change itself: bind `current` to the setting and write the setting in onPicked.
ColumnLayout {
    id: dd
    property var options: []
    property var current: null
    property int minWidth: 180
    property string placeholder: ""         // shown while `current` matches no option
    property int rows: 7                    // how many rows are visible at once, the list scrolls beyond that
    property bool open: false
    signal picked(var value)

    readonly property string currentLabel: {
        for (const o of options) if (o.value === current) return o.label;
        return placeholder;
    }

    spacing: 4

    Rectangle {
        Layout.minimumWidth: dd.minWidth
        Layout.alignment: Qt.AlignRight
        implicitWidth: Math.max(dd.minWidth, label.implicitWidth + 44)
        implicitHeight: 30
        radius: Theme.radius
        color: Theme.bgAlt
        border.color: dd.open || head.containsMouse ? Theme.accent : Theme.edge
        border.width: 1

        T { id: label; anchors { left: parent.left; leftMargin: 12; verticalCenter: parent.verticalCenter } text: dd.currentLabel.trim() }
        T {
            anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter }
            text: dd.open ? "▴" : "▾"
            color: Theme.sub
        }
        MouseArea {
            id: head
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: dd.open = !dd.open
        }
    }

    Rectangle {
        visible: dd.open
        Layout.alignment: Qt.AlignRight
        Layout.preferredWidth: Math.max(dd.minWidth, 220)
        implicitHeight: Math.min(dd.options.length, dd.rows) * 28 + 8
        radius: Theme.radius
        color: Theme.bg
        border.color: Theme.edge
        border.width: 1
        clip: true

        ListView {
            id: list
            anchors { fill: parent; margins: 4 }
            model: dd.options
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            delegate: Rectangle {
                required property var modelData
                width: list.width
                height: 28
                radius: Theme.radius
                color: modelData.value === dd.current ? Theme.tint(0.28) : (ma.containsMouse ? Theme.line : "transparent")
                T { anchors { left: parent.left; leftMargin: 10; verticalCenter: parent.verticalCenter } text: modelData.label; font.pixelSize: 12 }
                MouseArea {
                    id: ma
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: { dd.open = false; dd.picked(modelData.value); }
                }
            }
        }
    }
}
