import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

// After a screenshot (privos-screenshot): a small card in the corner with the picture, "Edit", "Copy" and "Delete"; it goes by itself.
// And the editor's window (ShotEditor.qml).
Scope {
    id: root

    IpcHandler {
        target: "shot"
        function taken(path: string): void { Session.shot = path; }
        function hide(): void { Session.shot = ""; }
        function edit(path: string): void { Session.shot = ""; Session.shotEdit = path; }
    }

    LazyLoader {
        active: Session.shot !== ""
        PanelWindow {
            screen: Screens.focusedScreen
            anchors { bottom: true; right: true }
            margins { bottom: Theme.gap; right: Theme.gap }
            exclusiveZone: 0
            implicitWidth: card.width
            implicitHeight: card.implicitHeight
            color: "transparent"
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "privos-shot"
            ShotCard { id: card }
        }
    }

    LazyLoader {
        active: Session.shotEdit !== ""
        FloatingWindow {
            title: "PrivOS Screenshot"          // Hyprland's window rule (hyprland.lua) floats and centres the window by this title
            implicitWidth: Math.min(1180, (Screens.focusedScreen?.width ?? 1180) - 48)
            implicitHeight: Math.min(800, (Screens.focusedScreen?.height ?? 720) - 72)
            minimumSize: Qt.size(560, 360)
            color: Theme.bg
            onClosed: Session.shotEdit = ""
            ShotEditor { anchors.fill: parent; file: Session.shotEdit; onDone: Session.shotEdit = "" }
        }
    }
}
