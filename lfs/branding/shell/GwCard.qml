import QtQuick
import QtQuick.Layouts

// A card of the gateway desktop: title and content
Rectangle {
    id: card
    property string title: ""
    default property alias content: body.data

    color: Theme.panel      // nearly opaque: the picture behind it must not make the text hard to read
    radius: Theme.radius
    border.color: Theme.edge
    border.width: 1
    implicitHeight: col.implicitHeight + 28

    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 14 }
        spacing: 8
        T { visible: card.title !== ""; text: card.title; color: Theme.teal; font.weight: Font.DemiBold }
        ColumnLayout { id: body; Layout.fillWidth: true; spacing: 5 }
    }
}
