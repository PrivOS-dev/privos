import QtQuick
import QtQuick.Layouts
import Quickshell

// Privacy and security: locking, the account password, what the machine lets out, the system check.
ColumnLayout {
    id: page
    spacing: 14

    SetCard {
        title: I18n.tr("Screen lock")
        visible: !Role.priv
        SetRow {
            title: I18n.tr("Lock the screen when idle")
            hint: I18n.tr("After this long without a key or a mouse movement. The password of this account unlocks it.")
            SetDropdown {
                options: [{ value: 0, label: I18n.tr("Never") }, { value: 1, label: "1 " + I18n.tr("minute") }, { value: 5, label: "5 " + I18n.tr("minutes") },
                          { value: 10, label: "10 " + I18n.tr("minutes") }, { value: 15, label: "15 " + I18n.tr("minutes") }, { value: 30, label: "30 " + I18n.tr("minutes") },
                          { value: 60, label: "60 " + I18n.tr("minutes") }]
                current: Prefs.get("autolock", 0)
                onPicked: value => Prefs.set("autolock", value)
            }
        }
        SetRow {
            title: I18n.tr("Lock now")
            hint: I18n.tr("Super + L does the same.")
            GwButton { label: I18n.tr("Lock"); tint: Theme.accent; onClicked: { Session.settingsOpen = false; Session.locked = true; } }
        }
        SetRow {
            title: I18n.tr("Password of this account")
            hint: I18n.tr("Opens a terminal that asks for the old and the new password.")
            GwButton { label: I18n.tr("Change"); tint: Theme.amber; onClicked: Quickshell.execDetached(["kitty", "--single-instance", "passwd"]) }
        }
    }

    SetAppLock { visible: !Role.priv }
    SetKeystick {}
    SetSecureBoot {}

    SetCard {
        title: I18n.tr("Vault")
        SetRow {
            title: I18n.tr("Lock the vault when it is not used")
            hint: I18n.tr("It is locked with the screen and with the Files window, too. After typing a password (Super + P) it stays open for this long.")
            SetDropdown {
                options: [1, 5, 10, 30, 60].map(n => ({ value: n, label: n + " " + (n === 1 ? I18n.tr("minute") : I18n.tr("minutes")) }))
                current: Prefs.get("filesAutolock", 10)
                onPicked: value => Prefs.set("filesAutolock", value)
            }
        }
        SetRow {
            title: I18n.tr("Passwords, 2FA codes and notes")
            hint: I18n.tr("They are in the vault, in the Files window.")
            GwButton { label: I18n.tr("Open"); tint: Theme.accent; onClicked: Vault.show("logins") }
        }
    }

    SetCard {
        title: I18n.tr("Private session")
        visible: Role.priv
        T {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.sub
            text: I18n.tr("Private session: logging out or shutting down erases everything in it.") + " "
                  + I18n.tr("The guest has no password, so there is no lock screen. Settings made here are erased with the rest.")
        }
    }

    SetCard {
        title: I18n.tr("What leaves this machine")
        Component.onCompleted: Net.refresh()
        SetRow {
            title: Net.viaVpn.length > 0 ? I18n.tr("Tor, and a VPN for some apps") : I18n.tr("Only Tor")
            hint: Net.viaVpn.length > 0
                  ? I18n.tr("These apps use the VPN and nothing else: %1. Everything else goes through Tor. A firewall blocks every other connection.").replace("%1", Net.viaVpn.map(id => AppLock.nameOf(id)).join(", "))
                  : I18n.tr("Everything goes through Tor. A firewall blocks every other connection: if Tor stops, nothing gets out.")
            T { text: Sys.netText; color: Sys.netColor }
        }
    }

    SetCard {
        title: I18n.tr("Check")
        SetRow {
            title: I18n.tr("System check")
            hint: I18n.tr("Looks at the kernel settings, the firewall, the services and the accounts, and says what is not as it should be.")
            GwButton {
                label: I18n.tr("Run")
                tint: Theme.accent
                onClicked: Quickshell.execDetached(["kitty", "--single-instance", "sh", "-c", "privos-check; printf '\\n%s ' \"" + I18n.tr("Press Enter to close.") + "\"; read x"])
            }
        }
    }
}
