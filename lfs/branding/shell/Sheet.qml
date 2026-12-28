import QtQuick
import QtQuick.Layouts

// A question or a small form in front of a page of the vault: a title, a text, what is put into it, "Cancel" and the button that does it
Item {
    id: sheet
    property string title: ""
    property string text: ""
    property string error: ""
    property string ok: ""                     // the word on the button ("" = there is only "Close")
    property string cancel: ok !== "" ? I18n.tr("Cancel") : I18n.tr("Close")
    property bool danger: false
    property int cardWidth: 440
    default property alias content: slot.data
    signal accepted()
    signal closed()

    visible: false
    z: 50
    function open() { error = ""; visible = true; forceActiveFocus(); }
    function close() { if (visible) { visible = false; closed(); } }
    function enter(event) { if (event.isAutoRepeat) return; if (ok !== "") accepted(); else close(); }
    Keys.onReturnPressed: event => enter(event)
    Keys.onEnterPressed: event => enter(event)
    Keys.onEscapePressed: close()

    Rectangle {
        anchors.fill: parent
        color: "#000000"
        opacity: 0.6
        MouseArea { anchors.fill: parent; hoverEnabled: true; onClicked: sheet.close(); onWheel: {} }
    }
    Rectangle {
        anchors.centerIn: parent
        width: Math.min(sheet.cardWidth, parent.width - 32)
        height: col.implicitHeight + 40
        radius: Theme.radius
        color: Theme.bgAlt
        border { color: Theme.edge; width: 1 }
        MouseArea { anchors.fill: parent }          // a click on the card is not a click on the dark part

        ColumnLayout {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 20 }
            spacing: 12
            T { Layout.fillWidth: true; text: sheet.title; font { pixelSize: 15; weight: Font.DemiBold } wrapMode: Text.Wrap }
            T { visible: text !== ""; Layout.fillWidth: true; text: sheet.text; color: Theme.sub; wrapMode: Text.Wrap }
            ColumnLayout { id: slot; Layout.fillWidth: true; spacing: 8; visible: children.length > 0 }
            T { visible: text !== ""; Layout.fillWidth: true; text: sheet.error; color: Theme.red; wrapMode: Text.Wrap }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: 8
                AppsButton { label: sheet.cancel; onClicked: sheet.close() }
                AppsButton { visible: sheet.ok !== ""; label: sheet.ok; kind: sheet.danger ? "danger" : "primary"; onClicked: sheet.accepted() }
            }
        }
    }
}
