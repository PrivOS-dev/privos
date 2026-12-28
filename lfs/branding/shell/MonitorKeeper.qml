import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import "places.js" as Places

// Keeps the screens in their places while they are plugged in and out, go to sleep and wake up, and sees to it that there always is a picture: also on a
// screen that is plugged in where another one with other settings was.
// What and why: places.js. It looks whenever Screens has a new list, and speaks to Hyprland only when something is wrong.
Scope {
    id: root

    property var mem: ({ known: {}, forced: "", names: "" })
    property bool fresh: false                      // Hyprland has read its configuration again since the last look
    property string said: ""                        // the last words, and how often in a row: what does not help three times does not help
    property int again: 0

    function look() {
        if (HyprConf.confirming || Screens.monitors.length === 0) return;                  // Settings is trying something: hands off
        const before = root.mem.names;
        const p = Places.plan(Screens.monitors, Prefs.get("monitors", null), root.mem, root.fresh);
        root.mem = p.mem;
        root.fresh = false;
        const text = HyprConf.monitorLines(p.rules).join("\n");
        root.again = text === root.said && before === p.mem.names ? root.again + 1 : 0;
        root.said = text;
        if (text === "" || root.again > 2) return;
        tell.command = [HyprConf.hyprctl, "eval", text];
        tell.running = true;
    }

    Component.onCompleted: look()
    Connections {
        target: Screens
        function onMonitorsChanged() { root.look(); }
    }
    Connections {
        target: HyprConf
        function onConfirmingChanged() { if (!HyprConf.confirming) soon.restart(); }
    }
    Connections {
        target: Hyprland
        function onRawEvent(event) { if (event.name === "configreloaded") root.fresh = true; }
    }
    // Hyprland does not say when another screen is plugged in where one is switched off in Settings. The kernel does
    Process {
        running: Object.values(Prefs.get("monitors", null) || {}).some(s => s && s.enabled === false)
        command: ["udevadm", "monitor", "--udev", "--subsystem-match=drm"]
        stdout: SplitParser { onRead: line => { if (line.indexOf(" change ") > 0) later.restart(); } }
    }
    Timer { id: later; interval: 1000; onTriggered: Screens.refresh() }
    Process { id: tell; onExited: soon.restart() }
    Timer { id: soon; interval: 300; onTriggered: Screens.refresh() }
}
