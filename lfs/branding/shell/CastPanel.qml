import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

// The card under the red sign in the bar: which app sees what, and the button that ends it. `privos-shell casting stop` does the same.
Scope {
    id: root

    IpcHandler {
        target: "casting"
        function stop(): void { Casting.stopAll(); }
        function list(): string { return JSON.stringify(Casting.list.map(c => ({ app: c.app, what: c.what, name: c.name }))); }
        function show(): void { if (Casting.active) Session.castOpen = !Session.castOpen; }
    }

    LazyLoader {
        active: Session.castOpen
        PanelWindow {
            screen: Screens.focusedScreen
            anchors { top: true; bottom: true; left: true; right: true }
            exclusionMode: ExclusionMode.Ignore
            color: "transparent"
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "privos-casting"
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand

            MouseArea { anchors.fill: parent; onClicked: Session.castOpen = false }
            CastList {
                anchors { top: parent.top; right: parent.right; topMargin: Theme.bar + Theme.gap; rightMargin: Theme.gap }
                focus: true
                Keys.onEscapePressed: Session.castOpen = false
            }
        }
    }
}
