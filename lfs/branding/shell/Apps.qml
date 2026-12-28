import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

// The Apps window: `privos-shell apps`, Super+A, or "Apps" in the launcher. A normal floating window (Hyprland floats and centres it
// by its title: see hyprland.lua) that exists only while it is open. Its helper (AppsStore) outlives it while a download is running.
Scope {
    id: root

    IpcHandler {
        target: "apps"
        function toggle(): void { Session.appsOpen = !Session.appsOpen; }
        function open(page: string): void {
            if (page !== "") { Session.appsPage = page; Session.appsApp = ""; }
            Session.appsOpen = true;
        }
        // the page of one app (`privos-shell apps app org.example.App`): for other programs and for the tests
        function app(id: string): void {
            if (/^[A-Za-z0-9_][A-Za-z0-9_.-]*$/.test(id)) { Session.appsApp = id; Session.appsOpen = true; }
        }
    }

    LazyLoader {
        active: Session.appsOpen

        FloatingWindow {
            title: "PrivOS Apps"          // Hyprland's window rule (hyprland.lua) floats and centres the window by this title
            implicitWidth: Math.min(1060, (Screens.focusedScreen?.width ?? 1060) - 48)
            implicitHeight: Math.min(700, (Screens.focusedScreen?.height ?? 740) - 96)
            minimumSize: Qt.size(680, 440)
            color: Theme.bg
            onClosed: Session.appsOpen = false

            AppsView { anchors.fill: parent }
        }
    }
}
