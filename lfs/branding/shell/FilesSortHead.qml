import QtQuick
import QtQuick.Layouts

// A heading of the list of files; a click sorts by it (and again the other way round)
Item {
    id: h
    required property FilesStore store
    property string label: ""
    property string key: ""
    property bool alignRight: false
    readonly property bool on: h.store.sortKey === key

    implicitHeight: 30

    RowLayout {
        anchors.fill: parent
        spacing: 4
        Item { visible: h.alignRight; Layout.fillWidth: true }
        T { text: h.label; color: h.on ? Theme.text : Theme.dim; font.pixelSize: 11; font.weight: Font.DemiBold }
        T { visible: h.on; text: h.store.sortAsc ? FilesText.iconSortUp : FilesText.iconSortDown; color: Theme.sub; font.pixelSize: 11 }
        Item { visible: !h.alignRight; Layout.fillWidth: true }
    }
    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: h.store.sortBy(h.key)
    }
}
