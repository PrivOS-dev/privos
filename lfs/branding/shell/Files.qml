import QtQuick
import Quickshell
import Quickshell.Io

// The Files window: `privos-shell files [PATH]`, Super+E, or "Files" in the launcher. A normal floating window (Hyprland floats and
// centres it by its title: see hyprland.lua) that exists only while it is open. Closing it locks the vault (see FilesStore; its store is in Vault.qml).
Scope {
    id: root

    IpcHandler {
        target: "files"
        function toggle(): void { Session.filesOpen = !Session.filesOpen; }
        // a folder (or a file: its folder is shown and the file is selected); "" = the home folder
        function open(path: string): void {
            if (Session.filesOpen) {
                if (path !== "") Vault.store.showPath(path);
                return;
            }
            Session.filesStart = path;
            Session.filesOpen = true;
        }
    }

    LazyLoader {
        active: Session.filesOpen && !AppLock.isLocked("privos-files")       // (locked: AppLock asks for the PIN and opens it then)

        FloatingWindow {
            title: "PrivOS Files"          // Hyprland's window rule (hyprland.lua) floats and centres the window by this title
            implicitWidth: Math.min(1100, (Screens.focusedScreen?.width ?? 1100) - 48)
            implicitHeight: Math.min(720, (Screens.focusedScreen?.height ?? 760) - 96)
            minimumSize: Qt.size(720, 460)
            color: Theme.bg
            visible: !Vault.away              // (while the screen is read for a QR code it is not in the way)
            onClosed: Session.filesOpen = false

            FilesView { anchors.fill: parent; store: Vault.store }
        }
    }
}
