pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// What opens the encrypted disk at the start (docs/INSTALL.md, "The key stick"). The root side, /usr/lib/privos/keystick/keystick, answers on a socket, one line of
// JSON for each question, and says by itself when a stick comes or goes. One connection as long as the page is open: root's password, once it was right,
// counts for that connection.
Singleton {
    id: root

    property bool wanted: false             // the page is open
    property bool access: false             // this session may ask
    property var now: ({})                  // the last answer
    readonly property var ways: now.ways ?? []                          // [{slot, kind, name, made, here, works}]
    readonly property string chip: now.chip ?? "none"                   // the chip of this computer: "ok" | "locked" | "blind" | "none" | "failed"
    readonly property var sticks: now.sticks ?? []                      // [{path, seq, name, size, why, boots, slot, old}]
    property bool busy: false
    property string message: ""
    property string code: ""                // the new emergency code, as long as it is on the screen
    signal done(string what)                // what was asked for is done

    function reasonOf(code) {
        switch (code) {
        case "bad-password": return I18n.tr("That is not root's password.");
        case "locked": return I18n.tr("Too many wrong passwords. Wait a minute.");
        case "no-root-password": return I18n.tr("Root has no password yet.");
        case "need":
        case "have": return I18n.tr("That does not open the disk.");
        case "stick": return I18n.tr("This stick is not there any more, or something on it is in use.");
        case "write": return I18n.tr("The stick could not be written. Take another one.");
        case "erase": return I18n.tr("The stick could not be set up anew. Take another one.");
        case "small": return I18n.tr("This stick is too small.");
        case "full": return I18n.tr("There is no room for another key.");
        case "spare":
        case "last": return I18n.tr("Make an emergency code first. If only sticks open the disk and they break, your data is gone.");
        case "code": return I18n.tr("Make an emergency code first. If the chip breaks or is cleared, nothing else opens the disk.");
        case "chip-locked": return I18n.tr("Too many wrong passphrases: the chip takes a break. Try again later.");
        case "chip-none": return I18n.tr("The chip does not answer.");
        case "chip-failed":
        case "chip-blind": return I18n.tr("The chip did not take the key.");
        }
        return I18n.tr("Something went wrong.");
    }
    // is there a stick that opens the disk without typing anything? but: this one does not count
    function ready(but) { return (now.ready ?? []).some(s => s !== but); }

    property string doing: ""
    // {do: "state" | "make" | "code" | "code-keep" | "phrase" | "chip" | "remove" | "pulled", password, have, ...}
    function ask(req) {
        if (busy) return;
        busy = true;
        message = "";
        doing = req.do;
        sock.next = JSON.stringify(req) + "\n";
        if (sock.connected) sock.go();
        else sock.connected = true;
    }
    onWantedChanged: {
        if (wanted) return ask({ do: "state" });
        sock.connected = false;
        busy = false;
        message = "";
        code = "";
        now = {};
    }

    Socket {
        id: sock
        path: "/run/privos/keystick.sock"
        property string next: ""
        function go() { write(next); flush(); next = ""; }
        onConnectedChanged: {
            if (connected) { if (next !== "") go(); }
            else if (root.busy) { root.busy = false; root.message = root.reasonOf(""); }
        }
        onError: { root.busy = false; root.access = false; }
        parser: SplitParser {
            onRead: line => {
                let o = null;
                try { o = JSON.parse(line); } catch (e) { return; }
                root.access = true;
                if (o.event === true) { root.now = o; return; }
                root.busy = false;
                if (o.ok !== true) {
                    if (o.unlocked === true) root.now = Object.assign({}, root.now, { unlocked: true });
                    root.message = root.reasonOf(o.error ?? "");
                    return;
                }
                root.code = o.code ?? "";
                root.now = o;
                root.done(root.doing);
            }
        }
    }
}
