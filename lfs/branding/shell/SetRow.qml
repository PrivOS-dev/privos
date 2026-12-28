import QtQuick
import QtQuick.Layouts

// One line of a settings page: what it is (and a hint under it) on the left, the control on the right
RowLayout {
    id: row
    property string title: ""
    property string hint: ""
    default property alias control: slot.data

    Layout.fillWidth: true
    spacing: 18

    // a control taller than a normal one (a dropdown with its list open) takes the top: the text stays next to the
    // control instead of drifting to the middle of the tall row
    readonly property bool tall: slot.implicitHeight > 44

    ColumnLayout {
        Layout.fillWidth: true
        Layout.alignment: row.tall ? Qt.AlignTop : Qt.AlignVCenter
        Layout.topMargin: row.tall ? 5 : 0
        spacing: 2
        T { Layout.fillWidth: true; text: row.title; wrapMode: Text.Wrap }
        T {
            Layout.fillWidth: true
            visible: row.hint !== ""
            text: row.hint
            color: Theme.dim
            font.pixelSize: 11
            wrapMode: Text.Wrap
        }
    }
    RowLayout { id: slot; Layout.alignment: row.tall ? Qt.AlignTop : Qt.AlignVCenter; spacing: 8 }
}
