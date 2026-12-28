import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import "media.js" as M

// The music card under the bar: a click on the title in the bar opens it. The keys of the keyboard (play, next, previous) come in here too:
// `privos-shell music play|next|previous|stop|show`.
Scope {
    id: root

    IpcHandler {
        target: "music"
        function play(): void { Media.toggle(); }
        function next(): void { Media.next(); }
        function previous(): void { Media.previous(); }
        function stop(): void { Media.stop(); }
        function show(): void { Session.musicOpen = !Session.musicOpen; }
    }
    // nothing to show any more: the card goes
    Connections { target: Media; function onPlayerChanged() { if (!Media.player) Session.musicOpen = false; } }

    LazyLoader {
        active: Session.musicOpen
        PanelWindow {
            screen: Screens.focusedScreen
            anchors { top: true; bottom: true; left: true; right: true }
            exclusionMode: ExclusionMode.Ignore
            color: "transparent"
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "privos-music"
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand

            MouseArea { anchors.fill: parent; onClicked: Session.musicOpen = false }
            MediaCard {
                anchors { top: parent.top; right: parent.right; topMargin: Theme.bar + Theme.gap; rightMargin: Theme.gap }
                focus: true
                Keys.onEscapePressed: Session.musicOpen = false
                Keys.onSpacePressed: Media.toggle()
                Keys.onRightPressed: Media.next()
                Keys.onLeftPressed: Media.previous()
            }
        }
    }
}
