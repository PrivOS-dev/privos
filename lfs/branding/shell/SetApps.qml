import QtQuick
import QtQuick.Layouts

// Settings > Apps: which way every app has into the network, and which ones ask for a PIN
ColumnLayout {
    spacing: 14

    SetCard {
        title: I18n.tr("Internet and PIN, app by app")
        T {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.sub
            font.pixelSize: 12
            text: list.canRoute ? I18n.tr("Everything goes through Tor. An app can use the VPN instead: calls and downloads work then, and the servers it talks to see the address of the VPN, never yours. Without a VPN such an app has no internet. A change works at once.")
                : Net.mode === "gateway" ? I18n.tr("Behind a gateway VM everything goes through that VM.") : I18n.tr("Everything goes through Tor.")
        }
        RowLayout {
            visible: list.vpnMissing
            Layout.fillWidth: true
            spacing: 10
            T { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.amber; font.pixelSize: 12; text: I18n.tr("No VPN is on: the apps that use it have no internet.") }
            GwButton { label: I18n.tr("Set up"); tint: Theme.accent; onClicked: Session.settingsPage = "vpn" }
        }
        AppList { id: list; Layout.fillWidth: true }
        SetRow {
            visible: list.canRoute
            title: I18n.tr("Net watcher")
            hint: I18n.tr("Shows live which app talks to which server, and how much it sends.")
            GwButton { label: I18n.tr("Open"); tint: Theme.accent; onClicked: Session.settingsPage = "watch" }
        }
        T {
            visible: list.canLock
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.dim
            font.pixelSize: 11
            text: I18n.tr("The lock: this app opens only with your PIN (Privacy and security > App lock).")
        }
    }
}
