import QtQuick
import QtQuick.Layouts

// The keys of the desktop (they are in ~/.config/hypr/hyprland.lua; change them there)
ColumnLayout {
    id: page
    spacing: 14

    readonly property var groups: [
        { title: I18n.tr("Programs"), keys: [
            ["Super + Enter", I18n.tr("Terminal (kitty)")],
            ["Super + Shift + Enter", I18n.tr("Simple terminal (foot), should kitty fail")],
            ["Super", I18n.tr("Application launcher: press the key once")],
            ["Super + Space", I18n.tr("Application launcher")],
            ["Super + ,", I18n.tr("Settings")],
            ["Super + A", I18n.tr("Apps (install and update programs)")],
            ["Super + E", I18n.tr("Files (folders, the vault, sticks)")],
            ["Super + P", I18n.tr("Type a login of the vault into the window in front")],
            ["Super + C", I18n.tr("Read the QR code on the screen (2FA, Wi-Fi, addresses)")],
            ["Super + L", I18n.tr("Lock the screen")],
            ["Super + M", I18n.tr("End the session")] ] },
        { title: I18n.tr("Windows"), keys: [
            ["Super + Q", I18n.tr("Close the window")],
            ["Super + V", I18n.tr("Float or tile the window")],
            ["Super + J", I18n.tr("Change the split direction")],
            ["Super + arrows", I18n.tr("Focus the window in that direction")],
            ["Super + mouse", I18n.tr("Left button moves, right button resizes the window")] ] },
        { title: I18n.tr("Workspaces and screens"), keys: [
            ["Super + 1 ... 5", I18n.tr("Go to the workspace")],
            ["Super + Shift + 1 ... 5", I18n.tr("Move the window to the workspace")],
            ["Super + Ctrl + left / right", I18n.tr("Focus the next screen")],
            ["Super + Ctrl + Shift + left / right", I18n.tr("Move the window to the next screen")] ] },
        { title: I18n.tr("Screenshots"), keys: [
            ["Print", I18n.tr("Select an area (saved in Pictures)")],
            ["Shift + Print", I18n.tr("The whole screen (saved in Pictures)")] ] }
    ]

    Repeater {
        model: page.groups
        SetCard {
            id: card
            required property var modelData
            title: modelData.title
            Repeater {
                model: card.modelData.keys
                RowLayout {
                    id: line
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 16
                    Rectangle {
                        Layout.preferredWidth: 270
                        Layout.preferredHeight: 26
                        radius: Theme.radius
                        color: Theme.bg
                        border.color: Theme.edge
                        border.width: 1
                        T { anchors { left: parent.left; leftMargin: 10; verticalCenter: parent.verticalCenter } text: line.modelData[0]; color: Theme.soft; font.pixelSize: 12 }
                    }
                    T { Layout.fillWidth: true; text: line.modelData[1]; color: Theme.sub; wrapMode: Text.Wrap }
                }
            }
        }
    }
}
