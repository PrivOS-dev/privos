import QtQuick
import QtQuick.Layouts

// One file on its way, in or out: its name, how far it is, and what became of it
Item {
    id: row
    property string name: ""
    property real size: 0
    property real got: 0
    property string now: "run"                 // or "done", or something else that went wrong
    property string failed: I18n.tr("did not arrive")
    implicitHeight: 40

    ColumnLayout {
        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; rightMargin: 4 }
        spacing: 5
        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            T { Layout.fillWidth: true; text: row.name; elide: Text.ElideMiddle }
            T { text: row.now === "run" ? (row.size > 0 ? Math.floor(100 * row.got / row.size) + " %" : "") : FilesText.size(row.size); color: Theme.dim }
            T { visible: row.now !== "run"; text: row.now === "done" ? Sharing.iconDone : row.failed; color: row.now === "done" ? Theme.green : Theme.amber }
        }
        Rectangle {
            visible: row.now === "run"
            Layout.fillWidth: true
            implicitHeight: 2
            color: Theme.line
            Rectangle { width: row.size > 0 ? parent.width * Math.min(1, row.got / row.size) : 0; height: parent.height; color: Theme.accent }
        }
    }
}
