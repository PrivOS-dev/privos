import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

// System: what this machine is
ColumnLayout {
    id: page
    spacing: 14

    readonly property var info: Machine.info
    Component.onCompleted: Machine.watchers += 1
    Component.onDestruction: Machine.watchers -= 1

    SetCard {
        title: I18n.tr("This machine")
        Repeater {
            model: [
                [I18n.tr("System"), page.info.os ?? ""],
                [I18n.tr("Kernel"), page.info.kernel ?? ""],
                [I18n.tr("Name of the machine"), page.info.host ?? ""],
                [I18n.tr("Processor"), page.info.cpu ?? ""],
                [I18n.tr("Memory in use"), page.info.ram ?? ""],
                [I18n.tr("Disk"), page.info.disk ?? ""],
                [I18n.tr("Running for"), Machine.uptime(page.info.up ?? "")],
                [I18n.tr("Tor"), page.info.tor ?? ""],
                [I18n.tr("Account"), page.info.user ?? ""]
            ]
            RowLayout {
                id: line
                required property var modelData
                Layout.fillWidth: true
                spacing: 16
                T { Layout.preferredWidth: 200; text: line.modelData[0]; color: Theme.dim }
                T { Layout.fillWidth: true; text: line.modelData[1]; wrapMode: Text.Wrap }
            }
        }
    }

    SetCard {
        title: I18n.tr("Tools")
        SetRow {
            title: I18n.tr("Terminal")
            GwButton { label: I18n.tr("Open"); tint: Theme.accent; onClicked: Quickshell.execDetached(["kitty", "--single-instance"]) }
        }
        SetRow {
            title: I18n.tr("Summary with the logo")
            hint: "privos-fetch"
            GwButton {
                label: I18n.tr("Show")
                tint: Theme.accent
                onClicked: Quickshell.execDetached(["kitty", "--single-instance", "sh", "-c", "privos-fetch; printf '\\n%s ' \"" + I18n.tr("Press Enter to close.") + "\"; read x"])
            }
        }
        SetRow {
            title: I18n.tr("Hardware report")
            hint: I18n.tr("Which hardware was found, which driver took it, what is missing. No serial numbers, addresses or names: safe to share.")
            GwButton {
                label: I18n.tr("Show")
                tint: Theme.accent
                onClicked: Quickshell.execDetached(["kitty", "--single-instance", "sh", "-c", "privos-hwinfo | less -R"])
            }
            GwButton {
                label: I18n.tr("Save")
                onClicked: Quickshell.execDetached(["kitty", "--single-instance", "sh", "-c", "privos-hwinfo -o \"$HOME/hardware-report.txt\"; printf '\\n%s ' \"" + I18n.tr("Press Enter to close.") + "\"; read x"])
            }
        }
    }
}
