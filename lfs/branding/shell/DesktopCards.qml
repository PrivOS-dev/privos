import QtQuick
import Quickshell
import Quickshell.Wayland

// What the empty desktop shows besides the picture: the summary of the system (top left) and a text (top right). They lie under all
// windows, take no clicks and no keys, and go away while a window is open on this workspace: terminals let the desktop shine through.
// Settings > Appearance switches them off.
Scope {
    id: root

    required property var screen
    readonly property bool shown: Screens.isEmpty(screen)

    component Card: PanelWindow {
        id: win
        property bool on: true
        property alias content: holder.sourceComponent
        screen: root.screen
        visible: on && (root.shown || holder.opacity > 0.01)
        implicitWidth: holder.item ? holder.item.implicitWidth : 100
        implicitHeight: holder.item ? holder.item.implicitHeight : 100
        exclusionMode: ExclusionMode.Normal          // it begins below the bar
        color: "transparent"
        mask: Region {}
        WlrLayershell.layer: WlrLayer.Bottom
        WlrLayershell.namespace: "privos-desktop"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        Loader {
            id: holder
            anchors.fill: parent
            active: win.on
            opacity: root.shown ? 1 : 0
            Behavior on opacity { Anim { ms: 160 } }
        }
    }

    Card {
        on: Prefs.get("showSummary", true)
        anchors { top: true; left: true }
        margins { top: 20; left: 20 }
        content: DesktopSummary {
            readonly property bool watching: root.shown
            property bool counted: false
            function count(yes) { if (yes !== counted) { counted = yes; Machine.watchers += yes ? 1 : -1; if (yes && !Role.priv) Net.refresh(); } }
            onWatchingChanged: count(watching)
            Component.onCompleted: count(watching)
            Component.onDestruction: count(false)
        }
    }
    Card {
        on: Prefs.get("showHelp", true) && root.screen.width >= 1000
        anchors { top: true; right: true }
        margins { top: 20; right: 20 }
        content: DesktopText {
            maxHeight: root.screen.height - Theme.bar - 40
            readonly property bool here: root.shown
            onHereChanged: if (here) reload()            // the text may have been written meanwhile
        }
    }
}
