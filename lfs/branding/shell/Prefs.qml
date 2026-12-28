pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// The owner's settings (the Settings window): one small JSON file, ~/.config/privos/settings.json.
// A key that is not in the file means "the default", so a fresh account needs no file at all.
// A Private session's home is in RAM: its settings go away with the session, like everything else in it.
Singleton {
    id: root

    readonly property string dir: (Quickshell.env("HOME") ?? "") + "/.config/privos"
    property var data: ({})

    function get(key, def) {
        const v = data[key];
        return v === undefined || v === null ? def : v;
    }
    function set(key, value) {
        const d = Object.assign({}, data);
        d[key] = value;
        data = d;
        save();
    }
    function unset(key) {
        const d = Object.assign({}, data);
        delete d[key];
        data = d;
        save();
    }

    // written a moment after the last change (a slider sends many)
    function save() { saveTimer.restart(); }
    Timer { id: saveTimer; interval: 400; onTriggered: mk.running = true }
    Process {
        id: mk
        command: ["mkdir", "-p", root.dir]
        onExited: file.setText(JSON.stringify(root.data, null, 2) + "\n")
    }

    function parse(text) {
        try {
            const j = JSON.parse(text);
            if (j && typeof j === "object" && !Array.isArray(j)) root.data = j;
        } catch (e) {
            console.warn("settings.json is not valid JSON, ignored: " + e);
        }
    }

    FileView {
        id: file
        path: root.dir + "/settings.json"
        blockLoading: true
        printErrors: false                  // no file yet is normal
        onLoaded: root.parse(text())
    }
}
