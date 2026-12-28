pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland

// The monitors: what Hyprland knows about every one (also a switched-off one) and which screen has the focus.
// Windows that exist once (launcher, power menu, notifications, Settings) appear on the focused screen; the bar exists on every screen.
Singleton {
    id: root

    // `hyprctl monitors all -j`: name, description, width, height, refreshRate, x, y, scale, transform, disabled, mirrorOf,
    // availableModes ("1920x1080@60.00Hz", ...), activeWorkspace ... (a fake one can be put here by the preview harness)
    property var monitors: []
    property string hyprctl: "hyprctl"

    readonly property string focusedName: Hyprland.focusedMonitor?.name ?? ""
    readonly property var focusedScreen: byName(focusedName) ?? (Quickshell.screens.length > 0 ? Quickshell.screens[0] : null)

    // the main screen (the Gateway desktop shows its Tor control centre there only): the first one Hyprland knows that is switched on. It stays the main one:
    // Hyprland gives the numbers of screens that are gone to new ones, so a screen that is plugged in later would otherwise become the first one
    property string home: ""
    readonly property string mainName: {
        for (const m of monitors) if (!m.disabled && m.name === home) return home;
        return firstOn() || (Quickshell.screens.length > 0 ? Quickshell.screens[0].name : "");
    }
    function firstOn() {
        let best = null;
        for (const m of monitors) if (!m.disabled && m.name !== "FALLBACK" && (best === null || m.id < best.id)) best = m;      // FALLBACK: Hyprland's stand-in for none
        return best ? best.name : "";
    }
    onMonitorsChanged: if (home === "") home = firstOn()

    // no window is open on the workspace that this screen shows right now
    function isEmpty(screen) {
        const ws = screen ? Hyprland.monitorFor(screen)?.activeWorkspace : null;
        return !ws || ws.toplevels.values.length === 0;
    }

    function byName(name) {
        for (const s of Quickshell.screens) if (s.name === name) return s;
        return null;
    }
    function info(name) {
        for (const m of monitors) if (m.name === name) return m;
        return null;
    }

    function refresh() { if (!query.running) query.running = true; }

    Process {
        id: query
        command: [root.hyprctl, "monitors", "all", "-j"]
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const j = JSON.parse(text);
                    if (Array.isArray(j)) root.monitors = j;
                } catch (e) {
                    // Hyprland not reachable (yet): keep what we have
                }
            }
        }
    }

    // a screen came or went, or the configuration was reloaded: look again (the events come in bursts, so wait a moment)
    Timer { id: soon; interval: 400; onTriggered: root.refresh() }
    Connections {
        target: Hyprland
        function onRawEvent(event) {
            if (event.name.indexOf("monitor") === 0 || event.name === "configreloaded") soon.restart();
        }
    }
    Component.onCompleted: refresh()
}
