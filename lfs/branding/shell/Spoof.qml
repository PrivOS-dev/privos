pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// "Hardware Spoof" (docs/HARDWARE-SPOOF.md): the kernel tells programs another processor, mainboard, ... than the one that is there. The root side,
// /usr/lib/privos/spoof, answers on a socket, one line of JSON for each question. One connection as long as the page is open: root's password, once it was
// right, counts for that connection, and with the page it is closed.
Singleton {
    id: root

    property bool wanted: false             // the page is open
    property bool asked: false              // there has been an answer
    property bool access: false             // this session may do that
    property var now: ({})                  // the last answer
    readonly property bool on: now.on === true
    readonly property bool locked: on && now.open !== true              // what is really there is not shown: that takes root's password
    readonly property var chosen: now.set ?? ({})                       // part -> what was chosen for it
    readonly property var real: now.real ?? ({})                        // part -> {real, choices, best, why}
    readonly property var names: ["cpu", "gpu", "ram", "board", "numbers", "mac"]

    property bool busy: false
    property string message: ""

    function reasonOf(code) {
        switch (code) {
        case "bad-password": return I18n.tr("That is not root's password.");
        case "locked": return I18n.tr("Too many wrong passwords. Wait a minute.");
        case "no-root-password": return I18n.tr("Root has no password yet.");
        case "kernel": return I18n.tr("This kernel cannot do that.");
        case "choice": return I18n.tr("That does not fit this hardware.");
        default: return I18n.tr("Something went wrong.");
        }
    }
    function partName(p) {
        switch (p) {
        case "cpu": return I18n.tr("Processor");
        case "gpu": return I18n.tr("Graphics card");
        case "ram": return I18n.tr("Memory");
        case "board": return I18n.tr("Mainboard and BIOS");
        case "numbers": return I18n.tr("Serial numbers");
        }
        return I18n.tr("Network address");
    }

    // {do: "state" | "unlock" | "set" | "off", password, parts}
    function ask(req) {
        if (busy) return;
        busy = true;
        message = "";
        sock.next = JSON.stringify(req) + "\n";
        if (sock.connected) sock.go();
        else sock.connected = true;
    }
    onWantedChanged: {
        if (wanted) return ask({ do: "state" });
        sock.connected = false;
        busy = false;
        message = "";
        now = {};
        seen = null;
    }

    Socket {
        id: sock
        path: "/run/privos/spoof.sock"
        property string next: ""
        function go() { write(next); flush(); next = ""; }
        onConnectedChanged: {
            if (connected) { if (next !== "") go(); }
            else if (root.busy) { root.busy = false; root.message = root.reasonOf(""); }
        }
        onError: { root.busy = false; root.asked = true; root.access = false; }
        parser: SplitParser {
            onRead: line => {
                let o = null;
                try { o = JSON.parse(line); } catch (e) { return; }
                root.busy = false;
                root.asked = true;
                root.access = true;
                if (o.ok === true) root.now = o;
                else root.message = root.reasonOf(o.error ?? "");
            }
        }
    }

    // ---- what a program sees now: the same questions a program asks, by a program without rights
    property var seen: null
    readonly property bool looking: probe.running
    function look() { if (!probe.running) probe.running = true; }
    Process {
        id: probe
        command: ["privos-hardware", "--json"]
        stdout: StdioCollector { onStreamFinished: { try { root.seen = JSON.parse(text); } catch (e) {} } }
    }

    // ---- it is chosen but not in force: that has to be said at every login. (The guest of the Private session cannot read the file and cannot change it)
    FileView {
        path: "/run/privos/spoof.json"
        printErrors: false
        onLoaded: {
            let o = {};
            try { o = JSON.parse(text()); } catch (e) { return; }
            const left = (o.left ?? []).map(p => root.partName(p)).join(", ");
            if (o.on !== true || left !== "") tell.text = root.trouble(o.why ?? "", left);
            if (tell.text !== "") tell.start();
        }
    }
    function trouble(why, left) {
        switch (why) {
        case "unfinished": return I18n.tr("The last start with the chosen values did not get through, so this one was made without them.");
        case "safe": return I18n.tr("The computer was started with safe graphics. That start is always made without the chosen values.");
        case "kernel": return I18n.tr("This kernel cannot do that.");
        case "refused": return I18n.tr("The kernel did not take the chosen values.");
        }
        return left === "" ? "" : I18n.tr("They were made for other hardware than what is in this computer now: %1").arg(left);
    }
    Timer {
        id: tell
        property string text: ""
        interval: 3500
        onTriggered: Graphics.say(I18n.tr("Programs see the real hardware"), text + " " + I18n.tr("More about it: Settings > Hardware Spoof."))
    }
    function start() {}                                                 // (shell.qml: a singleton lives as soon as somebody calls it)
}
