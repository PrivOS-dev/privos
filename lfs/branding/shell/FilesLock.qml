import QtQuick
import QtQuick.Layouts

// The page of the vault while it is closed: ask for the password, make the vault the first time, and show the recovery key once
Item {
    id: pg
    required property FilesStore store

    property bool useKey: false            // the recovery key instead of the password
    property bool reveal: false            // show what is typed
    property bool wroteDown: false
    property bool makeKey: true
    property string localError: ""
    readonly property string state: pg.store.vaultState
    readonly property bool showKey: pg.store.recoveryKey !== ""
    readonly property string error: localError !== "" ? localError : pg.store.lockError

    function focusField() { focusTimer.restart(); }
    // the recovery key in lines of four groups, so that no group is torn apart at the end of a line
    function groupsOf(k) {
        const g = k.split("-"), lines = [];
        for (let i = 0; i < g.length; i += 4) lines.push(g.slice(i, i + 4).join("-"));
        return lines.join("\n");
    }
    Component.onCompleted: focusField()
    onVisibleChanged: if (visible) { wroteDown = false; localError = ""; pw1.text = ""; pw2.text = ""; focusField(); }
    Connections { target: pg.store; function onVaultStateChanged() { pg.localError = ""; pg.focusField(); } }
    Timer { id: focusTimer; interval: 60; onTriggered: if (pg.visible && !pg.showKey) pw1.input.forceActiveFocus() }

    function submitUnlock() {
        if (pg.store.working || pw1.text === "") return;
        const s = pw1.text;
        pw1.text = "";
        pg.localError = "";
        pg.store.unlock(s, pg.useKey);
    }
    function submitCreate() {
        if (pg.store.working) return;
        if (pw1.text.length < 8) { pg.localError = FilesText.error({ code: "short" }); return; }
        if (pw1.text !== pw2.text) { pg.localError = I18n.tr("The two passwords are not the same."); return; }
        const s = pw1.text;
        pw1.text = "";
        pw2.text = "";
        pg.localError = "";
        pg.store.createVault(s, pg.makeKey);
    }

    Flickable {
        id: fl
        anchors.fill: parent
        contentWidth: width
        contentHeight: col.implicitHeight + 80
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: col
            width: Math.min(460, fl.width - 56)
            x: (fl.width - width) / 2
            y: Math.max(44, (fl.height - col.implicitHeight) / 3)
            spacing: 12

            // ---- the recovery key of a vault that was just made
            T { visible: pg.showKey; Layout.fillWidth: true; text: I18n.tr("Your vault is ready"); font.pixelSize: 20; font.weight: Font.DemiBold }
            T {
                visible: pg.showKey
                Layout.fillWidth: true
                text: I18n.tr("This is your recovery key. If you forget the password, it is the only way into the vault. It is shown this one time only.")
                color: Theme.sub
                wrapMode: Text.Wrap
            }
            Rectangle {
                visible: pg.showKey
                Layout.fillWidth: true
                implicitHeight: keyText.implicitHeight + 28
                radius: Theme.radius
                color: Theme.bgAlt
                border.color: Theme.edge
                border.width: 1
                TextEdit {
                    id: keyText
                    anchors { fill: parent; margins: 14 }
                    readOnly: true
                    selectByMouse: true
                    text: pg.groupsOf(pg.store.recoveryKey)
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: 14
                    wrapMode: TextEdit.NoWrap
                }
            }
            T {
                visible: pg.showKey
                Layout.fillWidth: true
                text: I18n.tr("Write it on paper and keep the paper somewhere safe. Do not save it on this computer. Anybody who has the key can open the vault.")
                color: Theme.amber
                wrapMode: Text.Wrap
                font.pixelSize: 12
            }
            RowLayout {
                visible: pg.showKey
                spacing: 10
                Rectangle {
                    implicitWidth: 20; implicitHeight: 20; radius: Theme.radius
                    color: pg.wroteDown ? Theme.accent : "transparent"
                    border.color: pg.wroteDown ? Theme.accent : Theme.dim
                    border.width: 1
                    T { anchors.centerIn: parent; visible: pg.wroteDown; text: "✓"; color: Theme.accentInk; font.pixelSize: 13; font.weight: Font.Bold }
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: pg.wroteDown = !pg.wroteDown }
                }
                T { text: I18n.tr("I wrote the recovery key down"); MouseArea { anchors.fill: parent; onClicked: pg.wroteDown = !pg.wroteDown } }
            }
            AppsButton {
                visible: pg.showKey
                kind: "primary"
                label: I18n.tr("Continue")
                enabled: pg.wroteDown
                onClicked: pg.store.recoveryKey = ""
            }

            // ---- no encryption library
            T { visible: !pg.showKey && !pg.store.library; Layout.fillWidth: true; text: I18n.tr("The vault cannot be used"); font.pixelSize: 20; font.weight: Font.DemiBold }
            T {
                visible: !pg.showKey && !pg.store.library
                Layout.fillWidth: true
                text: FilesText.error({ code: "crypto" })
                color: Theme.red
                wrapMode: Text.Wrap
            }

            // ---- a message while the helper starts (or when it cannot)
            T {
                visible: !pg.showKey && pg.store.library && pg.state === "unknown"
                Layout.fillWidth: true
                text: pg.store.fault !== "" ? pg.store.fault : I18n.tr("Starting ...")
                color: pg.store.fault !== "" ? Theme.red : Theme.dim
                wrapMode: Text.Wrap
            }

            // ---- the vault is closed: the password
            T {
                visible: !pg.showKey && pg.store.library && pg.state === "locked"
                text: FilesText.iconLock
                font.pixelSize: 34
                color: Theme.sub
            }
            T { visible: !pg.showKey && pg.store.library && pg.state === "locked"; Layout.fillWidth: true; text: I18n.tr("The vault is locked"); font.pixelSize: 20; font.weight: Font.DemiBold }
            T {
                visible: !pg.showKey && pg.store.library && pg.state === "locked"
                Layout.fillWidth: true
                text: I18n.tr("Closing this window or locking the screen locks it again.")
                color: Theme.dim
                wrapMode: Text.Wrap
            }

            // ---- no vault yet: make it
            T { visible: !pg.showKey && pg.store.library && pg.state === "none"; Layout.fillWidth: true; text: I18n.tr("Make your vault"); font.pixelSize: 20; font.weight: Font.DemiBold }
            T {
                visible: !pg.showKey && pg.store.library && pg.state === "none"
                Layout.fillWidth: true
                text: I18n.tr("The vault is a place for what must stay private. Everything in it is encrypted with a password you choose. Everything outside it stays as it is.")
                color: Theme.sub
                wrapMode: Text.Wrap
            }
            T {
                visible: !pg.showKey && pg.store.library && pg.state === "none"
                Layout.fillWidth: true
                text: I18n.tr("If you lose the password and have no recovery key, nobody can open the vault again. The way it is built is new and has not been checked by outside experts: keep another copy of anything important.")
                color: Theme.amber
                wrapMode: Text.Wrap
                font.pixelSize: 12
            }

            T {
                visible: !pg.showKey && pg.store.library && pg.state === "none" && Role.priv
                Layout.fillWidth: true
                text: I18n.tr("This is a Private session: everything in the home folder, a vault too, is erased when the session ends.")
                color: Theme.red
                wrapMode: Text.Wrap
                font.pixelSize: 12
            }

            // ---- the fields
            RowLayout {
                visible: !pg.showKey && pg.store.library && (pg.state === "locked" || pg.state === "none")
                Layout.fillWidth: true
                spacing: 6
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    GwField {
                        id: pw1
                        Layout.fillWidth: true
                        secret: !pg.reveal
                        focusColor: Theme.accent
                        placeholder: pg.state === "none" ? I18n.tr("Choose a password") : pg.useKey ? I18n.tr("Recovery key") : I18n.tr("Password")
                        enabled: !pg.store.working
                        onAccepted: { if (pg.state === "none") pw2.input.forceActiveFocus(); else pg.submitUnlock(); }
                    }
                    GwField {
                        id: pw2
                        visible: pg.state === "none"
                        Layout.fillWidth: true
                        secret: !pg.reveal
                        focusColor: Theme.accent
                        placeholder: I18n.tr("The same password again")
                        enabled: !pg.store.working
                        onAccepted: pg.submitCreate()
                    }
                }
                FilesButton { Layout.alignment: Qt.AlignTop; icon: pg.reveal ? FilesText.iconEyeOff : FilesText.iconEye; on: pg.reveal; onClicked: pg.reveal = !pg.reveal }
            }
            T {
                visible: !pg.showKey && pg.store.library && pg.state === "none"
                Layout.fillWidth: true
                text: I18n.tr("At least 8 characters. A few words in a row are better than one word with odd symbols.")
                color: Theme.dim
                font.pixelSize: 11
                wrapMode: Text.Wrap
            }
            RowLayout {
                visible: !pg.showKey && pg.store.library && pg.state === "none"
                spacing: 10
                Rectangle {
                    implicitWidth: 20; implicitHeight: 20; radius: Theme.radius
                    color: pg.makeKey ? Theme.accent : "transparent"
                    border.color: pg.makeKey ? Theme.accent : Theme.dim
                    border.width: 1
                    T { anchors.centerIn: parent; visible: pg.makeKey; text: "✓"; color: Theme.accentInk; font.pixelSize: 13; font.weight: Font.Bold }
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: pg.makeKey = !pg.makeKey }
                }
                T { text: I18n.tr("Also make a recovery key (recommended)"); MouseArea { anchors.fill: parent; onClicked: pg.makeKey = !pg.makeKey } }
            }

            T { visible: pg.error !== "" && !pg.showKey; Layout.fillWidth: true; text: pg.error; color: Theme.red; wrapMode: Text.Wrap }
            T {
                visible: pg.store.working
                Layout.fillWidth: true
                text: pg.state === "none" ? I18n.tr("Making the vault ...") : I18n.tr("Opening the vault ... this takes a moment on purpose.")
                color: Theme.dim
                wrapMode: Text.Wrap
            }

            RowLayout {
                visible: !pg.showKey && pg.store.library && (pg.state === "locked" || pg.state === "none")
                spacing: 12
                AppsButton {
                    kind: "primary"
                    label: pg.state === "none" ? I18n.tr("Make the vault") : I18n.tr("Unlock")
                    enabled: !pg.store.working
                    onClicked: { if (pg.state === "none") pg.submitCreate(); else pg.submitUnlock(); }
                }
                T {
                    visible: pg.state === "locked"
                    text: pg.useKey ? I18n.tr("Use the password instead") : I18n.tr("Use the recovery key instead")
                    color: Theme.sub
                    font.underline: true
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: { pg.useKey = !pg.useKey; pg.localError = ""; pw1.text = ""; pg.focusField(); } }
                }
            }
        }
    }
}
