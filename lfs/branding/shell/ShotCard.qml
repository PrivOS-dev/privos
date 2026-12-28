import QtQuick
import QtQuick.Layouts
import Quickshell

// The card with the screenshot that was just made
Rectangle {
    id: card
    width: 268
    implicitHeight: col.implicitHeight + 20
    color: Theme.bg
    border { width: 1; color: Theme.edge }
    radius: Theme.radius

    readonly property string file: Session.shot
    HoverHandler { id: hover }
    Timer { interval: 8000; running: !hover.hovered; onTriggered: Session.shot = "" }

    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 10 }
        spacing: 8
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: Math.max(40, Math.min(150, thumb.implicitHeight * (col.width / Math.max(1, thumb.implicitWidth))))
            color: Theme.bgAlt
            Image {
                id: thumb
                anchors.fill: parent
                source: card.file === "" ? "" : "file://" + card.file.split("/").map(encodeURIComponent).join("/")
                fillMode: Image.PreserveAspectFit
                asynchronous: true
                cache: false
                sourceSize: Qt.size(496, 300)
            }
            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: { Session.shotEdit = card.file; Session.shot = ""; } }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            AppsButton { label: I18n.tr("Edit"); kind: "primary"; onClicked: { Session.shotEdit = card.file; Session.shot = ""; } }
            AppsButton { label: I18n.tr("Copy"); onClicked: { Quickshell.execDetached(["sh", "-c", "exec wl-copy --type image/png < \"$1\"", "sh", card.file]); Session.shot = ""; } }
            Item { Layout.fillWidth: true }
            FilesButton { icon: Theme.glyph(0xF01B4); kind: "danger"; onClicked: { Quickshell.execDetached(["rm", "-f", "--", card.file]); Session.shot = ""; } }
        }
    }
}
