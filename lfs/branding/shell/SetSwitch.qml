import QtQuick

// An on/off switch. It does not change itself: bind `checked` to the setting and write the setting in onToggled.
Rectangle {
    id: sw
    property bool checked: false
    property bool enabled: true
    signal toggled(bool value)

    implicitWidth: 44
    implicitHeight: 24
    radius: Theme.radius
    opacity: enabled ? 1 : 0.4
    color: checked ? Theme.accent : Theme.line
    Behavior on color { ColorAnimation { duration: Theme.dur(140) } }
    border.color: area.containsMouse && enabled ? Theme.soft : Theme.edge
    border.width: 1

    Rectangle {
        width: 18
        height: 18
        radius: Theme.radius
        y: 3
        x: sw.checked ? sw.width - width - 3 : 3
        color: sw.checked ? Theme.accentInk : Theme.text      // dark knob on the light grey accent, white on a coloured one
        Behavior on x { Anim { ms: 150 } }
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: sw.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: if (sw.enabled) sw.toggled(!sw.checked)
    }
}
