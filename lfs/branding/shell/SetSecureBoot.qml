import QtQuick
import QtQuick.Layouts

// Settings > Privacy and security: Secure Boot with the keys of this computer. See SecureBoot.qml.
SetCard {
    id: card
    property string form: ""                // what is being done: "on" | "off" | "renew"
    readonly property var now: SecureBoot.now
    readonly property string how: SecureBoot.how
    readonly property bool chip: Keystick.ways.some(w => w.kind === "chip")

    visible: SecureBoot.access
    title: "Secure Boot"
    hint: I18n.tr("This computer then starts only what your PrivOS has signed. If somebody exchanges files of the start while it is switched off, it does not start any more.")

    Binding { target: SecureBoot; property: "wanted"; value: Session.settingsOpen }
    Connections { target: SecureBoot; function onDone(what) { if (what !== "state") card.form = ""; } }
    function begin(what) { card.form = what; SecureBoot.message = ""; }
    function names() {
        switch (how) {
        case "on": return [I18n.tr("It is on"), I18n.tr("With keys that this computer has made itself.")];
        case "restart": return [I18n.tr("It counts from the next start on"), I18n.tr("The UEFI has the keys of this computer now.")];
        case "switch": return [I18n.tr("Switched off in the UEFI"), I18n.tr("The UEFI has the keys of this computer, but there is a switch of its own for Secure Boot. Turn it on in the menu of the UEFI.")];
        case "loader": return [I18n.tr("The boot loader is not signed"), I18n.tr("Something has replaced it. With Secure Boot on, PrivOS would not start.")];
        case "ready": return [I18n.tr("It is off"), I18n.tr("The UEFI is in setup mode: it takes your keys now.")];
        case "keys": return [now.on ? I18n.tr("It is on, but not with your keys") : I18n.tr("It is off"),
                             I18n.tr("First the UEFI has to forget the keys it has. In its menu, under Secure Boot, choose \"Reset to Setup Mode\", \"Clear keys\" or \"Delete all keys\", and save. Then start PrivOS and come back here.")];
        }
        return [I18n.tr("Not possible here"), I18n.tr("Secure Boot needs a 64-bit UEFI. This computer was started in the old way, as a BIOS does it.")];
    }

    SetRow {
        title: card.names()[0]
        hint: card.names()[1]
        GwButton { visible: card.how === "restart"; label: I18n.tr("Restart"); tint: Theme.accent; onClicked: Session.powerRequested("reboot") }
        GwButton { visible: ["switch", "keys"].indexOf(card.how) >= 0 && card.now.menu === true; label: I18n.tr("To the UEFI menu"); tint: Theme.accent; onClicked: card.begin("menu") }
        GwButton { visible: card.how === "ready"; label: I18n.tr("Turn on ..."); tint: Theme.accent; onClicked: card.begin("on") }
        GwButton { visible: card.how === "loader"; label: I18n.tr("Repair ..."); tint: Theme.accent; onClicked: card.begin("renew") }
        GwButton { visible: ["on", "restart", "switch"].indexOf(card.how) >= 0; label: I18n.tr("Turn off ..."); tint: Theme.amber; onClicked: card.begin("off") }
    }
    SetRow {
        visible: card.now.made === true && card.now.signed === true && card.now.old === true
        title: I18n.tr("A newer boot loader")
        hint: I18n.tr("This version of PrivOS brings one. The old one goes on working.")
        GwButton { label: I18n.tr("Renew ..."); tint: Theme.accent; onClicked: card.begin("renew") }
    }
    T {
        visible: (card.now.unsigned ?? []).length > 0
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Theme.red
        text: I18n.tr("Without a valid signature: %1. The boot loader refuses them. If you have changed them yourself, `privos-secureboot sign` as root signs them. If not, somebody else was at this computer.").arg((card.now.unsigned ?? []).join(", "))
    }
    T {
        visible: card.now.uefi === true && card.now.encrypted === false
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Theme.amber
        text: I18n.tr("The disk of this PrivOS is not encrypted: whoever takes it out can read the keys as well. Then this protects only a little.")
    }

    // ---- what is being done
    Rectangle { visible: card.form !== ""; Layout.fillWidth: true; implicitHeight: 1; color: Theme.edge }
    Loader {
        Layout.fillWidth: true
        active: card.form !== ""
        visible: active
        sourceComponent: card.form === "on" ? onForm : card.form === "menu" ? menuForm : card.form === "off" ? offForm : renewForm
    }

    component Line: T { Layout.fillWidth: true; wrapMode: Text.Wrap }
    // the end of every form: root's password, once; the button
    component Go: ColumnLayout {
        id: go
        property string label
        signal fire(var req)
        Layout.fillWidth: true
        spacing: 8
        Line { visible: card.chip; color: Theme.amber; text: I18n.tr("The chip of this computer does not open the disk after that. Have the emergency code at hand for the next start, and renew the key of the chip afterwards.") }
        Line { visible: SecureBoot.message !== ""; color: Theme.red; text: SecureBoot.message }
        Line { visible: SecureBoot.busy; color: Theme.sub; text: I18n.tr("One moment ...") }
        RootPassword {
            visible: !SecureBoot.unlocked
            ready: !SecureBoot.busy
            label: go.label
            onDone: password => go.fire({ password: password })
            onCancelled: card.begin("")
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Item { Layout.fillWidth: true }
            GwButton { label: I18n.tr("Cancel"); tint: Theme.sub; onClicked: card.begin("") }
            GwButton { visible: SecureBoot.unlocked; label: go.label; tint: Theme.accent; opacity: SecureBoot.busy ? 0.4 : 1; onClicked: go.fire({}) }
        }
    }

    Component {
        id: onForm
        ColumnLayout {
            id: turn
            property bool foreign: true
            readonly property bool bare: card.now.factory === 0          // the UEFI knows no certificates of the manufacturer
            spacing: 10
            Line { text: I18n.tr("Other systems on this computer start after that only if they are signed. Windows is. Another Linux is not, until you sign it yourself.") }
            Line { text: I18n.tr("A stick with PrivOS does not start either as long as Secure Boot is on. To install again, switch it off in the menu of the UEFI first.") }
            SetRow {
                visible: !turn.bare
                title: I18n.tr("Keep the certificates of the manufacturer")
                hint: turn.foreign ? I18n.tr("Windows needs them, and so does the firmware of many graphics cards.")
                                   : I18n.tr("Only what was signed here starts. If your graphics card needs one of them, the screen stays dark: then switch Secure Boot off in the UEFI.")
                SetSwitch { checked: turn.foreign; onToggled: value => turn.foreign = value }
            }
            Line {
                visible: turn.bare
                color: Theme.amber
                text: I18n.tr("This UEFI has no certificates of the manufacturer. A graphics card with firmware of its own may stay dark after that, and Windows does not start. If that happens, switch Secure Boot off in the UEFI.")
            }
            Go { label: I18n.tr("Turn on"); onFire: req => SecureBoot.ask(Object.assign(req, { do: "on", foreign: turn.foreign })) }
        }
    }
    Component {
        id: menuForm
        ColumnLayout {
            spacing: 10
            Line { text: I18n.tr("The computer restarts now and opens the menu of the UEFI. Save your work first.") }
            Line { visible: SecureBoot.message !== ""; color: Theme.red; text: SecureBoot.message }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                GwButton { label: I18n.tr("Cancel"); tint: Theme.sub; onClicked: card.begin("") }
                GwButton { label: I18n.tr("Restart"); tint: Theme.accent; onClicked: SecureBoot.ask({ do: "menu" }) }
            }
        }
    }
    Component {
        id: offForm
        ColumnLayout {
            spacing: 10
            Line { text: I18n.tr("The plain boot loader comes back, and the keys of this computer are deleted. The UEFI goes into setup mode: in its menu the keys of the manufacturer can be restored.") }
            Go { label: I18n.tr("Turn off"); onFire: req => SecureBoot.ask(Object.assign(req, { do: "off" })) }
        }
    }
    Component {
        id: renewForm
        ColumnLayout {
            spacing: 10
            Line { text: I18n.tr("The boot loader is built again from the files of this PrivOS and signed.") }
            Go { label: I18n.tr("Renew"); onFire: req => SecureBoot.ask(Object.assign(req, { do: "renew" })) }
        }
    }
}
