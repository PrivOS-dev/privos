import QtQuick
import QtQuick.Layouts

// A boxed remark: a text in a card, optionally with a coloured edge (tint) and a button
Rectangle {
    id: note
    property string text: ""
    property color tint: Theme.edge
    property string buttonLabel: ""
    property string buttonKind: "normal"
    property bool buttonEnabled: true
    signal buttonClicked()

    Layout.fillWidth: true
    implicitHeight: lay.implicitHeight + 24
    radius: Theme.radius
    color: Theme.bgAlt
    border.color: tint
    border.width: 1

    RowLayout {
        id: lay
        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 14 }
        spacing: 14
        T { Layout.fillWidth: true; text: note.text; wrapMode: Text.Wrap; color: Theme.sub }
        AppsButton {
            visible: note.buttonLabel !== ""
            label: note.buttonLabel
            kind: note.buttonKind
            enabled: note.buttonEnabled
            onClicked: note.buttonClicked()
        }
    }
}
