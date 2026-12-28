import QtQuick

// The icon of an app: a file (the catalog), a name of the icon theme (an installed app), or its first letter on a grey tile
Item {
    id: ic
    property string source: ""          // "/path/to/icon.png" or "image://icon/name" ("" = none)
    property string fallback: ""        // the name of the app
    property int size: 40

    implicitWidth: size
    implicitHeight: size

    Rectangle {
        anchors.fill: parent
        visible: img.status !== Image.Ready
        radius: Theme.radius
        color: Theme.line
        T {
            anchors.centerIn: parent
            text: ic.fallback.substring(0, 1).toUpperCase()
            color: Theme.sub
            font.pixelSize: ic.size * 0.45
            font.weight: Font.DemiBold
        }
    }
    Image {
        id: img
        anchors.fill: parent
        visible: status === Image.Ready
        source: ic.source === "" ? "" : ic.source.charAt(0) === "/" ? "file://" + ic.source : ic.source
        sourceSize.width: ic.size * 2
        sourceSize.height: ic.size * 2
        fillMode: Image.PreserveAspectFit
        asynchronous: true
        smooth: true
    }
}
