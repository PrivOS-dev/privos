import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

// The Settings window: `privos-shell settings`, Super+comma, or "Settings" in the launcher. A normal floating window
// (Hyprland floats and centres it by its title: see hyprland.lua); it exists only while it is open, so it costs no RAM the rest of the time.
Scope {
    id: root

    IpcHandler {
        target: "settings"
        function toggle(): void { Session.settingsOpen = !Session.settingsOpen; }
        function open(page: string): void {
            if (page !== "") Session.settingsPage = page;
            Session.settingsOpen = true;
        }
    }

    LazyLoader {
        active: Session.settingsOpen

        FloatingWindow {
            title: "PrivOS Settings"          // Hyprland's window rule (hyprland.lua) floats and centres the window by this title
            implicitWidth: Math.min(1000, (Screens.focusedScreen?.width ?? 1000) - 48)
            implicitHeight: Math.min(680, (Screens.focusedScreen?.height ?? 720) - 96)
            minimumSize: Qt.size(640, 420)
            color: Theme.bg
            onClosed: Session.settingsOpen = false

            SettingsView { anchors.fill: parent }
        }
    }
}
