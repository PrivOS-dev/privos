import QtQuick
import QtQuick.Layouts

// The question for the password of the vault inside a card (VaultCards.qml). It is not there when the vault is open.
ColumnLayout {
    id: ask
    property string why: ""
    readonly property string state: Vault.store.vaultState
    signal cancelled()
    visible: !Vault.open
    spacing: 10

    function take() { if (visible) field.input.forceActiveFocus(); }
    onStateChanged: take()
    Component.onCompleted: take()

    T { Layout.fillWidth: true; text: ask.state === "none" ? I18n.tr("There is no vault yet. Its password protects everything in it.") : ask.why; color: Theme.sub; wrapMode: Text.Wrap }
    RowLayout {
        visible: ask.state !== "none"
        Layout.fillWidth: true
        spacing: 8
        GwField {
            id: field
            Layout.fillWidth: true
            secret: true
            focusColor: Theme.accent
            placeholder: I18n.tr("Password of the vault")
            input.readOnly: Vault.store.working
            onAccepted: { const s = text; text = ""; Vault.store.unlock(s, false); }
            onCancelled: ask.cancelled()
        }
        AppsButton { label: I18n.tr("Unlock"); kind: "primary"; enabled: !Vault.store.working && ask.state === "locked"; onClicked: field.accepted() }
    }
    T {
        visible: text !== "" && ask.state !== "none"
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        text: Vault.store.fault !== "" ? Vault.store.fault : Vault.store.working ? I18n.tr("Opening the vault ... this takes a moment on purpose.") : Vault.store.lockError
        color: Vault.store.working ? Theme.dim : Theme.red
    }
    AppsButton { visible: ask.state === "none"; label: I18n.tr("Make the vault"); kind: "primary"; onClicked: { ask.cancelled(); Vault.show("files"); } }
}
