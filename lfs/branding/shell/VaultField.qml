import QtQuick
import QtQuick.Layouts

// One line of a login: what it is, the value, and small buttons on the right (what is put into it)
ColumnLayout {
    id: f
    property string label: ""
    property string value: ""
    property color tone: Theme.text
    property bool lines: false                 // a text of several lines
    default property alias buttons: slot.data
    spacing: 2
    Layout.fillWidth: true

    T { text: f.label; color: Theme.dim; font.pixelSize: 11 }
    RowLayout {
        Layout.fillWidth: true
        spacing: 2
        T {
            Layout.fillWidth: true
            Layout.minimumHeight: 30
            text: f.value
            color: f.tone
            wrapMode: f.lines ? Text.Wrap : Text.NoWrap
            elide: f.lines ? Text.ElideNone : Text.ElideRight
        }
        RowLayout { id: slot; spacing: 0; Layout.alignment: Qt.AlignTop }
    }
    Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.line; opacity: 0.6 }
}
