import QtQuick
import QtQuick.Layouts
import Quickshell

// Notifications
ColumnLayout {
    spacing: 14

    SetCard {
        title: I18n.tr("Notifications")
        SetRow {
            title: I18n.tr("Do not disturb")
            hint: I18n.tr("Notifications are not shown while this is on.")
            SetSwitch { checked: Prefs.get("dnd", false); onToggled: value => Prefs.set("dnd", value) }
        }
        SetRow {
            title: I18n.tr("Show a notification")
            hint: I18n.tr("To see how they look.")
            GwButton {
                label: I18n.tr("Test")
                tint: Theme.accent
                // (there is no notify-send in PrivOS: the same call over D-Bus)
                onClicked: Quickshell.execDetached(["busctl", "--user", "call", "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                                                    "org.freedesktop.Notifications", "Notify", "susssasa{sv}i", "PrivOS", "0", "",
                                                    I18n.tr("Hello from PrivOS"), I18n.tr("This is a test notification"), "0", "0", "8000"])
            }
        }
    }
}
