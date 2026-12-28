import QtQuick
import QtQuick.Layouts

// A group of settings on a page: a title and rows (SetRow) below it
Rectangle {
    id: card
    property string title: ""
    property string hint: ""
    default property alias content: body.data

    Layout.fillWidth: true
    color: Theme.bgAlt
    radius: Theme.radius
    border.color: Theme.edge
    border.width: 1
    implicitHeight: col.implicitHeight + 28

    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 14 }
        spacing: 10
        T {
            visible: card.title !== ""
            text: card.title
            color: Theme.soft
            font.weight: Font.DemiBold
        }
        T {
            visible: card.hint !== ""
            Layout.fillWidth: true
            text: card.hint
            color: Theme.dim
            font.pixelSize: 11
            wrapMode: Text.Wrap
        }
        ColumnLayout { id: body; Layout.fillWidth: true; spacing: 12 }
    }
}
