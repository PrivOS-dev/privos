import QtQuick
import QtQuick.Layouts

// A question in front of the Files window: a name for a new folder, a new name, "really delete?" and "this will not be encrypted"
Item {
    id: dlg
    required property FilesStore store

    readonly property var d: dlg.store.dialog
    readonly property bool hasInput: d.kind === "mkdir" || d.kind === "rename"
    visible: d.kind !== ""
    z: 50

    function accept() {
        if (dlg.hasInput && input.text === "") return;
        dlg.store.submitDialog(input.text);
    }
    onVisibleChanged: if (visible) {
        input.text = d.value ?? "";
        if (hasInput) { input.input.forceActiveFocus(); input.input.select(0, d.kind === "rename" && input.text.lastIndexOf(".") > 0 ? input.text.lastIndexOf(".") : input.text.length); }
        else dlg.forceActiveFocus();
    }
    Keys.onReturnPressed: accept()
    Keys.onEnterPressed: accept()
    Keys.onEscapePressed: dlg.store.closeDialog()

    Rectangle {
        anchors.fill: parent
        color: "#000000"
        opacity: 0.55
        MouseArea { anchors.fill: parent; onClicked: dlg.store.closeDialog() }
    }

    Rectangle {
        anchors.centerIn: parent
        width: Math.min(460, parent.width - 40)
        height: col.implicitHeight + 40
        radius: Theme.radius
        color: Theme.bgAlt
        border.color: Theme.edge
        border.width: 1
        MouseArea { anchors.fill: parent }          // a click on the card is not a click on the dark part

        ColumnLayout {
            id: col
            anchors { fill: parent; margins: 20 }
            spacing: 12

            T { Layout.fillWidth: true; text: dlg.d.title ?? ""; font.pixelSize: 15; font.weight: Font.DemiBold; wrapMode: Text.Wrap }
            T {
                visible: (dlg.d.text ?? "") !== ""
                Layout.fillWidth: true
                text: dlg.d.text ?? ""
                color: dlg.d.kind === "leave" ? Theme.amber : Theme.sub
                wrapMode: Text.Wrap
            }
            GwField {
                id: input
                visible: dlg.hasInput
                Layout.fillWidth: true
                focusColor: Theme.accent
                onAccepted: dlg.accept()
                onCancelled: dlg.store.closeDialog()
            }
            T { visible: (dlg.d.error ?? "") !== ""; Layout.fillWidth: true; text: dlg.d.error ?? ""; color: Theme.red; wrapMode: Text.Wrap }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: 8
                AppsButton { label: I18n.tr("Cancel"); onClicked: dlg.store.closeDialog() }
                AppsButton { label: dlg.d.ok ?? ""; kind: dlg.d.danger ? "danger" : "primary"; onClicked: dlg.accept() }
            }
        }
    }
}
