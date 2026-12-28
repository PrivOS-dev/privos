import QtQuick

// A button of the Apps window. kind: "normal", "primary" (filled with the accent colour) or "danger" (red). `enabled: false` greys it out.
Rectangle {
    id: b
    property string label: ""
    property string kind: "normal"
    readonly property color tint: kind === "danger" ? Theme.red : Theme.accent
    signal clicked()

    implicitWidth: txt.implicitWidth + 28
    implicitHeight: 30
    radius: Theme.radius
    opacity: enabled ? 1 : 0.4
    color: kind === "primary" ? (area.pressed ? Qt.darker(Theme.accent, 1.25) : area.containsMouse ? Qt.lighter(Theme.accent, 1.1) : Theme.accent)
                              : area.pressed ? Qt.rgba(tint.r, tint.g, tint.b, 0.35) : area.containsMouse ? Theme.line : Theme.bgAlt
    border.color: kind === "primary" ? Theme.accent : area.containsMouse ? tint : kind === "danger" ? Qt.rgba(tint.r, tint.g, tint.b, 0.55) : Theme.edge
    border.width: 1
    Behavior on color { ColorAnimation { duration: Theme.dur(110) } }
    Behavior on border.color { ColorAnimation { duration: Theme.dur(110) } }

    T {
        id: txt
        anchors.centerIn: parent
        text: b.label
        color: b.kind === "primary" ? Theme.accentInk : b.kind === "danger" ? Theme.red : Theme.text
        font.weight: b.kind === "primary" ? Font.DemiBold : Font.Normal
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: b.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: if (b.enabled) b.clicked()
    }
}
