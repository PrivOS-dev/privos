import QtQuick
import QtQuick.Layouts

// The list of what is in the folder (or of what a search found), with the headings to sort by
Item {
    id: list
    required property FilesStore store
    signal chosen()
    signal asked(point where)                                    // for the menu: a point of the window

    // for the Menu key: next to the row that is chosen
    function ask() {
        const i = list.store.anchor, row = i >= 0 && list.store.selected.length > 0 ? lv.itemAtIndex(i) : null;
        if (row !== null) list.asked(row.mapToItem(null, 60, row.height));
        else list.asked(lv.mapToItem(null, 60, 12));
    }

    readonly property var rows: list.store.rows
    readonly property string empty: {
        if (list.store.fault !== "") return list.store.fault;
        if (list.store.listError !== "") return list.store.listError;
        if (list.store.searching) return I18n.tr("Searching ...");
        if (list.store.results !== null) return I18n.tr("Nothing found.");
        if (list.store.listing && !list.store.loaded) return I18n.tr("Loading ...");
        if (!list.store.loaded) return "";
        if (list.store.entries.length > 0 && !list.store.showHidden) return I18n.tr("There are only hidden files here. Turn on Hidden files to see them.");
        return I18n.tr("This folder is empty.");
    }

    Item {
        id: head
        anchors { left: parent.left; right: parent.right; top: parent.top }
        height: 30
        RowLayout {
            anchors { fill: parent; leftMargin: 6 + 14 + 34; rightMargin: 6 + 14 }      // the margins of the list and of a row; 34 = the icon and the gap
            spacing: 12
            FilesSortHead { store: list.store; Layout.fillWidth: true; label: I18n.tr("Name"); key: "name" }
            FilesSortHead { store: list.store; Layout.preferredWidth: 80; label: I18n.tr("Size"); key: "size"; alignRight: true }
            FilesSortHead { store: list.store; Layout.preferredWidth: 80; label: I18n.tr("Modified"); key: "date" }
        }
        Rectangle { anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 14; rightMargin: 14 } height: 1; color: Theme.line }
    }

    ListView {
        id: lv
        anchors { left: parent.left; right: parent.right; top: head.bottom; bottom: parent.bottom; topMargin: 4; leftMargin: 6; rightMargin: 6 }
        clip: true
        model: list.rows
        boundsBehavior: Flickable.StopAtBounds
        spacing: 1
        delegate: FilesRow { store: list.store; onChosen: list.chosen(); onAsked: where => list.asked(where) }
        onContentYChanged: list.store.touch()                    // scrolling counts as "somebody is here" (for the idle lock)

        Connections {
            target: list.store
            function onAnchorChanged() { if (list.store.anchor >= 0 && list.store.anchor < lv.count) lv.positionViewAtIndex(list.store.anchor, ListView.Contain); }
        }
    }

    // clicking the empty part under the last row lets go of the choice
    MouseArea {
        id: space
        anchors { left: parent.left; right: parent.right; top: head.bottom; bottom: parent.bottom }
        z: -1
        acceptedButtons: list.store.pick === null ? Qt.LeftButton | Qt.RightButton : Qt.LeftButton
        onClicked: mouse => {
            list.store.clearSelection();
            list.chosen();
            if (mouse.button === Qt.RightButton) list.asked(space.mapToItem(null, mouse.x, mouse.y));
        }
    }

    // scroll bar
    Rectangle {
        visible: lv.contentHeight > lv.height
        anchors.right: parent.right
        anchors.rightMargin: 2
        y: lv.y + lv.visibleArea.yPosition * lv.height
        width: 4
        height: Math.max(24, lv.visibleArea.heightRatio * lv.height)
        radius: Theme.radius
        color: Theme.line
    }

    T {
        visible: list.rows.length === 0 && list.empty !== ""
        anchors { horizontalCenter: parent.horizontalCenter; verticalCenter: parent.verticalCenter; verticalCenterOffset: 10 }
        width: Math.min(parent.width - 60, 420)
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
        text: list.empty
        color: list.store.listError !== "" || list.store.fault !== "" ? Theme.red : Theme.dim
    }
}
