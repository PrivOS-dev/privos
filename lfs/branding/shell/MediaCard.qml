import QtQuick
import QtQuick.Layouts
import "media.js" as M

// What plays: title, artist, how far it is, the three buttons, and the other programs that have something to play
Rectangle {
    id: card
    width: 360
    implicitHeight: col.implicitHeight + 28
    color: Theme.bg
    border { width: 1; color: Theme.edge }
    radius: Theme.radius

    readonly property var p: Media.player
    MouseArea { anchors.fill: parent }              // a click on the card does not close it
    // a player does not say every second where it is: ask while somebody looks
    Timer { interval: 1000; running: card.visible && Media.playing; repeat: true; onTriggered: if (card.p) card.p.positionChanged() }

    component Button: Rectangle {
        id: b
        property string icon: ""
        property bool able: true
        property int size: 20
        signal clicked()
        implicitWidth: 54
        implicitHeight: 38
        color: area.containsMouse && able ? Theme.line : "transparent"
        opacity: able ? 1 : 0.3
        T { anchors.centerIn: parent; text: b.icon; font.pixelSize: b.size; color: Theme.accent }
        MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; cursorShape: b.able ? Qt.PointingHandCursor : Qt.ArrowCursor; onClicked: if (b.able) b.clicked() }
    }

    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 14 }
        spacing: 8
        T { text: Media.program; color: Theme.dim; font.pixelSize: 11; Layout.fillWidth: true; elide: Text.ElideRight }
        T { text: Media.title; font.weight: Font.DemiBold; Layout.fillWidth: true; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight }
        T { visible: text !== ""; text: Media.artist; color: Theme.sub; Layout.fillWidth: true; elide: Text.ElideRight }

        RowLayout {
            visible: card.p !== null && card.p.lengthSupported && card.p.positionSupported && card.p.length > 0
            Layout.fillWidth: true
            spacing: 10
            T { text: card.p ? M.time(card.p.position) : ""; color: Theme.dim; font.pixelSize: 11 }
            Rectangle {
                id: track
                Layout.fillWidth: true
                implicitHeight: 4
                color: Theme.line
                Rectangle { height: parent.height; width: card.p && card.p.length > 0 ? parent.width * Math.max(0, Math.min(1, card.p.position / card.p.length)) : 0; color: Theme.accent }
                MouseArea {
                    anchors { fill: parent; topMargin: -8; bottomMargin: -8 }
                    enabled: card.p !== null && card.p.canSeek
                    cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                    onClicked: mouse => card.p.position = card.p.length * mouse.x / track.width
                }
            }
            T { text: card.p ? M.time(card.p.length) : ""; color: Theme.dim; font.pixelSize: 11 }
        }

        RowLayout {
            Layout.alignment: Qt.AlignHCenter
            spacing: 14
            Button { icon: Theme.iconPrevious; able: card.p !== null && card.p.canGoPrevious; onClicked: Media.previous() }
            Button { icon: Media.playing ? Theme.iconPause : Theme.iconPlay; size: 28; able: card.p !== null && card.p.canTogglePlaying; onClicked: Media.toggle() }
            Button { icon: Theme.iconNext; able: card.p !== null && card.p.canGoNext; onClicked: Media.next() }
        }

        // the others: a click makes one of them the one that the bar and the keys mean
        Repeater {
            model: Media.players.filter(p => p !== Media.player && Media.lineOf(p) !== "")
            Rectangle {
                id: other
                required property var modelData
                Layout.fillWidth: true
                implicitHeight: 30
                color: otherArea.containsMouse ? Theme.line : Theme.bgAlt
                T {
                    anchors { left: parent.left; right: parent.right; margins: 10; verticalCenter: parent.verticalCenter }
                    text: M.clean(other.modelData.identity) + (Media.hides(other.modelData) ? "" : ": " + Media.lineOf(other.modelData))
                    color: Theme.sub
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
                MouseArea { id: otherArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: Media.choose(other.modelData) }
            }
        }
    }
}
