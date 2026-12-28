pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import "night.js" as Night

// The night light: warmer colours in the evening (Settings > Displays). The program privos-nightlight sets the gamma table of the graphics
// card; it runs only while the colours are not neutral. Where the card has no such table (a virtual machine, the plain driver of a very new
// card) Hyprland filters the picture instead.
Singleton {
    id: root

    readonly property string mode: ["evening", "always"].includes(Prefs.get("nightMode", "off")) ? Prefs.get("nightMode", "off") : "off"
    readonly property int from: clean(Prefs.get("nightFrom", 1200), 1200)        // minutes after midnight
    readonly property int to: clean(Prefs.get("nightTo", 420), 420)
    readonly property int warmth: Math.max(10, Math.min(100, Math.round(Number(Prefs.get("nightWarmth", 60)) || 60)))
    function clean(v, def) { const n = Math.round(Number(v)); return n >= 0 && n < 1440 ? n : def; }

    property int trying: 0                          // the warmth that Settings is showing while its slider moves (0: none)
    function show(warmth) { trying = warmth; back.stop(); }
    function shown() { back.restart(); }
    Timer { id: back; interval: 2500; onTriggered: root.trying = 0 }

    SystemClock { id: clock; precision: SystemClock.Minutes }
    readonly property int kelvin: trying > 0 ? Night.kelvinOf(trying) : Night.at(mode, from, to, warmth, clock.hours * 60 + clock.minutes)
    readonly property bool on: kelvin < Night.NEUTRAL

    function start() {}                             // shell.qml calls it: a singleton that nobody mentions does not exist

    // ---- by the graphics card
    property bool wanted: false                     // the program runs a moment longer than it is needed: the colours glide back
    onOnChanged: if (on) { ending.stop(); wanted = true; } else ending.restart()
    onKelvinChanged: tell()
    Component.onCompleted: wanted = on
    function tell() { if (tool.running) tool.write(root.kelvin + (root.trying > 0 ? " 120" : " 1500") + "\n"); }
    Timer { id: ending; interval: 1800; onTriggered: root.wanted = false }
    Timer { id: again; interval: 5000; onTriggered: if (root.wanted) tool.running = true }
    Process {
        id: tool
        running: root.wanted
        command: ["privos-nightlight"]
        stdinEnabled: true
        onStarted: root.tell()
        onExited: (code, status) => { if (root.wanted) again.restart(); }
        stdout: SplitParser {
            onRead: line => {
                const m = /^screens (\d+) (\d+)$/.exec(line.trim());
                if (m) root.filtered = m[1] === "0" && m[2] !== "0";
            }
        }
    }

    // ---- by a filter over the picture, when no screen can do it by itself
    property bool filtered: false
    property string nowFile: ""                     // Hyprland reads the file only when its name changes: two of them take turns
    readonly property int filter: filtered && wanted ? kelvin : Night.NEUTRAL
    onFilterChanged: later.restart()
    Timer { id: later; interval: 150; onTriggered: if (root.filter < Night.NEUTRAL) table.running = true; else root.use("") }
    Process {
        id: table
        command: ["privos-nightlight", "--table", String(root.filter)]
        stdout: StdioCollector {
            onStreamFinished: {
                const c = text.trim().split(" ");
                if (c.length !== 3) return;
                root.nowFile = (Quickshell.env("XDG_RUNTIME_DIR") ?? "/tmp") + "/privos-night-" + (root.nowFile.endsWith("a.frag") ? "b" : "a") + ".frag";
                shader.path = root.nowFile;
                shader.setText(Night.shader(c));
            }
        }
    }
    FileView { id: shader; printErrors: false; blockWrites: true; onSaved: root.use(root.nowFile) }
    function use(path) {
        if (path === "" && root.nowFile === "") return;
        if (path === "") root.nowFile = "";
        Quickshell.execDetached([HyprConf.hyprctl, "eval", 'hl.config({ decoration = { screen_shader = ' + HyprConf.q(path) + ' } })']);
    }
    Connections {
        target: Hyprland
        function onRawEvent(event) { if (event.name === "configreloaded" && root.nowFile !== "") later.restart(); }        // it has forgotten the filter
    }
}
