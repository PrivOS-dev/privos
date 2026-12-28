import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland

// The question for the PIN of a locked app (AppLock.qml), over everything on the screen that is in use
Scope {
    LazyLoader {
        active: AppLock.asking !== "" && !Session.locked

        PanelWindow {
            screen: Screens.focusedScreen
            anchors { top: true; bottom: true; left: true; right: true }
            exclusionMode: ExclusionMode.Ignore
            color: "transparent"
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "privos-applock"
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive

            Rectangle { anchors.fill: parent; color: "black"; opacity: 0.6 }
            MouseArea { anchors.fill: parent; onClicked: AppLock.dismiss() }
            AppLockCard { anchors.centerIn: parent }
        }
    }
}
