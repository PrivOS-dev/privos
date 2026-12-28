import QtQuick
import Quickshell
import Quickshell.Wayland

// The Gateway desktop: the Tor control centre (GatewayPanel.qml) on the wallpaper, below all windows. It goes away while a window is
// open on that workspace (terminals let the desktop shine through); every empty workspace shows the panel again.
Scope {
    id: root

    required property var screen

    PanelWindow {
        screen: root.screen
        visible: Screens.isEmpty(root.screen)          // (not the window's own screen: that one changes when the window shows or hides)
        anchors { top: true; bottom: true; left: true; right: true }
        exclusionMode: ExclusionMode.Ignore
        color: "transparent"
        WlrLayershell.layer: WlrLayer.Bottom
        WlrLayershell.namespace: "privos-gateway"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand

        GatewayPanel { anchors.fill: parent }
    }
}
