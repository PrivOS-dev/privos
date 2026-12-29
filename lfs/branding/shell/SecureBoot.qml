pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// Secure Boot with the keys of this computer (docs/INSTALL.md, "Secure Boot"). The root side, `privos-secureboot session`, answers on a socket, one line of JSON
// for each question. One connection as long as the page is open: root's password, once it was right, counts for that connection.
Singleton {
    id: root

    property bool wanted: false             // the page is open
    property bool access: false             // this session may ask
    property var now: ({})                  // the last answer: {uefi, on, setup, mine, signed, made, menu, old, fresh, unsigned, factory, encrypted}
    property bool unlocked: false
    property bool busy: false
    property string message: ""
    signal done(string what)

    // where it stands
    readonly property string how: now.uefi !== true ? "none" : now.mine && !now.signed ? "loader" : now.mine && now.on ? "on" : now.mine && now.fresh ? "restart" : now.mine ? "switch"
                                : now.setup ? "ready" : "keys"

    function reasonOf(code) {
        switch (code) {
        case "bad-password": return I18n.tr("That is not root's password.");
        case "locked": return I18n.tr("Too many wrong passwords. Wait a minute.");
        case "no-root-password": return I18n.tr("Root has no password yet.");
        case "setup": return I18n.tr("The UEFI is not in setup mode any more.");
        case "refused": return I18n.tr("The UEFI has not taken the keys. Nothing has changed for the next start.");
        case "esp": return I18n.tr("The partition with the boot loader was not found. Is PrivOS installed on this computer?");
        case "busy": return I18n.tr("An update is being installed. Try again when it is done.");
        case "menu": return I18n.tr("This UEFI cannot be opened from here. Press its key right after switching on, often Del or F2.");
        }
        return I18n.tr("Something went wrong.");
    }

    property string doing: ""
    // {do: "state" | "on" | "off" | "renew" | "menu", password, foreign}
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
        unlocked = false;
        message = "";
        now = {};
    }

    Socket {
        id: sock
        path: "/run/privos/secureboot.sock"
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
                root.busy = false;
                root.unlocked = o.unlocked === true;
                if (o.ok !== true) { root.message = root.reasonOf(o.error ?? ""); return; }
                root.now = o;
                root.done(root.doing);
            }
        }
    }
}
