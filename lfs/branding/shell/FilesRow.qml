import QtQuick
import QtQuick.Layouts

// One file or folder in the list. A click chooses it (Ctrl and Shift add more), a double click opens it, a right click asks for the menu.
Rectangle {
    id: row
    required property FilesStore store
    required property var modelData
    required property int index
    readonly property bool sel: row.store.selectedSet[modelData.path] === true
    readonly property bool found: row.store.results !== null          // in the results of a search the folder is shown, too
    signal chosen()
    signal asked(point where)                                         // (a point of the window)

    width: ListView.view.width
    height: found ? 46 : 36
    radius: Theme.radius
    color: sel ? Theme.tint(0.26) : area.containsMouse ? Theme.line : "transparent"
    Behavior on color { ColorAnimation { duration: Theme.dur(90) } }

    RowLayout {
        anchors { fill: parent; leftMargin: 14; rightMargin: 14 }
        spacing: 12

        T {
            text: FilesText.icon(row.modelData)
            font.pixelSize: 18
            color: row.modelData.kind === "dir" ? Theme.soft : Theme.sub
            Layout.preferredWidth: 22
            horizontalAlignment: Text.AlignHCenter
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 0
            RowLayout {
                spacing: 6
                T {
                    Layout.fillWidth: true
                    text: row.modelData.bad ? row.modelData.name + "  (?)" : row.modelData.name
                    color: row.modelData.bad ? Theme.amber : Theme.text
                    elide: Text.ElideMiddle
                }
                T { visible: row.modelData.link === true; text: FilesText.iconLink; color: Theme.dim; font.pixelSize: 12 }
            }
            T {
                visible: row.found
                Layout.fillWidth: true
                text: row.store.area === "vault" ? (row.modelData.dir ?? "") : row.store.tilde(row.modelData.dir ?? "")
                color: Theme.dim
                font.pixelSize: 10
                elide: Text.ElideLeft
            }
        }
        T {
            Layout.preferredWidth: 80
            horizontalAlignment: Text.AlignRight
            text: row.modelData.kind === "file" ? FilesText.size(row.modelData.size) : ""
            color: Theme.dim
        }
        T {
            Layout.preferredWidth: 80
            text: FilesText.date(row.modelData.mtime)
            color: Theme.dim
        }
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: row.store.pick === null ? Qt.LeftButton | Qt.RightButton : Qt.LeftButton
        onClicked: mouse => {
            const right = mouse.button === Qt.RightButton;
            if (!right || !row.sel) row.store.clickRow(row.index, right ? 0 : mouse.modifiers);
            row.chosen();
            if (right) row.asked(area.mapToItem(null, mouse.x, mouse.y));
        }
        onDoubleClicked: mouse => { if (mouse.button === Qt.LeftButton) row.store.open(row.modelData); }
    }
}
