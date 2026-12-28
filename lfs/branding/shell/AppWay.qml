import QtQuick

// The way of one app into the network: Tor | the VPN | none
Rectangle {
    id: way
    property string current: "tor"          // "tor", "vpn" or "none"
    property bool vpnOff: false             // it is set to the VPN and none is on
    signal picked(string value)

    implicitWidth: strip.implicitWidth + 4
    implicitHeight: 28
    radius: Theme.radius
    color: Theme.bg
    border { width: 1; color: Theme.edge }

    Row {
        id: strip
        anchors { fill: parent; margins: 2 }
        Repeater {
            model: [{ value: "tor", label: "Tor", tint: Theme.green }, { value: "vpn", label: Net.vpnName, tint: way.vpnOff ? Theme.amber : Theme.accent }, { value: "none", label: Theme.glyph(0xF073A), tint: Theme.red }]
            Rectangle {
                id: seg
                required property var modelData
                readonly property bool on: way.current === modelData.value
                width: modelData.value === "none" ? 30 : 70
                height: strip.height
                radius: Theme.radius
                color: on ? Qt.rgba(modelData.tint.r, modelData.tint.g, modelData.tint.b, 0.26) : area.containsMouse ? Theme.line : "transparent"
                Behavior on color { ColorAnimation { duration: Theme.dur(130) } }
                T { anchors.centerIn: parent; text: seg.modelData.label; font.pixelSize: 12; color: seg.on ? (seg.modelData.value === "vpn" && !way.vpnOff ? Theme.text : seg.modelData.tint) : Theme.sub }
                MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: if (!seg.on) way.picked(seg.modelData.value) }
            }
        }
    }
}
