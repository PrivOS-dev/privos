pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// Newer versions of PrivOS as Settings > Updates shows them. Everything goes through `privos-update ask`, which asks the root helper behind it;
// root's password goes there on standard input and is kept nowhere. Nothing is looked up on the network unless somebody presses the button.
Singleton {
    id: root

    readonly property string client: "/usr/sbin/privos-update"

    property bool wanted: false             // the page is open
    property bool asked: false              // there has been an answer
    property bool access: false             // the helper answers: this session may update
    property var now: ({})                  // its last answer
    readonly property var offer: now.offer ?? null
    readonly property string job: now.job ?? ""             // "check" or "get": that runs right now
    readonly property int build: now.build ?? 0
    readonly property int other: now.other ?? 0
    readonly property bool installed: other > 0 && now.other_next === true && now.other_new === true      // a new version waits for its first start
    readonly property string trouble: job === "" && now.failed === "get" && now.ready !== true ? reasonOf(now.error, "") : ""       // why the download stopped
    readonly property bool possible: now.key === true && (now.source ?? "") !== ""

    property bool busy: false
    property string busyWhat: ""
    property string message: ""
    property bool messageBad: false

    function day(epoch) { return epoch > 0 ? Qt.formatDate(new Date(epoch * 1000), "yyyy-MM-dd") : "?"; }
    function mb(bytes) { return Math.round(bytes / 1048576) + " MB"; }

    function reasonOf(code, text) {
        switch (code) {
        case "bad-password": return I18n.tr("That is not root's password.");
        case "locked": return I18n.tr("Too many wrong passwords. Wait a minute.");
        case "no-root-password": return I18n.tr("Root has no password yet.");
        case "no-net": return I18n.tr("The page of the project could not be reached through Tor. Is Tor connected?");
        case "no-release": return I18n.tr("There is no version with an update yet.");
        case "signature": return I18n.tr("The signature is wrong: this was not made by the PrivOS project. Nothing was changed.");
        case "older": return I18n.tr("The answer is older than an earlier one. Somebody may be holding back updates; try again later.");
        case "checksum": case "damaged": return I18n.tr("The file is damaged or not the one that was signed. Nothing was changed.");
        case "answer": return I18n.tr("The answer makes no sense to this version of PrivOS.");
        case "room": return I18n.tr("Not enough room on the disk.");
        case "busy": return I18n.tr("Another update is running.");
        case "iso": return I18n.tr("This PrivOS was started from the ISO, where nothing can be changed. Install it on a disk, or load the new ISO.");
        case "other-runs": return I18n.tr("This is the other version. Log in once more before you delete one of the two.");
        case "private": case "forbidden": case "no-service": return I18n.tr("Updates are only possible in the normal session.");
        default: return I18n.tr("Something went wrong.") + (text ? " (" + text + ")" : "");
        }
    }

    // what: "check", "get", "stop", "drop", or with root's password "install", "back", "clean"
    function run(what, password) {
        if (busy) return;
        busy = true;
        message = "";
        busyWhat = what === "check" ? I18n.tr("Asking through Tor. This can take a minute ...")
            : what === "install" ? I18n.tr("Checking and installing. This takes a few minutes; you can go on working ...") : I18n.tr("Working ...");
        act.what = what;
        act.payload = (password ?? "") + "\n";
        act.command = [client, "ask", what];
        act.running = true;
    }
    function take(text) {
        let o = null;
        try { o = JSON.parse(text.trim()); } catch (e) {}
        return o !== null && typeof o === "object" ? o : { ok: false, error: "no-service" };
    }

    onWantedChanged: if (wanted) { message = ""; poll.running = true; }

    Process {
        id: poll
        command: [root.client, "ask", "status"]
        stdout: StdioCollector {
            onStreamFinished: {
                const o = root.take(text);
                root.asked = true;
                root.access = o.ok === true;
                if (!root.access) return;
                root.now = o;
            }
        }
    }
    Process {
        id: act
        property string what: ""
        property string payload: ""
        stdinEnabled: true
        onStarted: { write(payload); payload = ""; }
        stdout: StdioCollector {
            onStreamFinished: {
                const o = root.take(text);
                root.busy = false;
                root.messageBad = o.ok !== true;
                root.message = root.messageBad ? root.reasonOf(o.error ?? "", o.text ?? "")
                    : act.what === "check" && o.newer !== true && !root.installed ? I18n.tr("This is the newest version.")
                    : act.what === "clean" ? I18n.tr("The other version is deleted.")
                    : act.what === "back" ? I18n.tr("Restart the computer and log in: the other version starts, with the settings it had when it last ran.")
                    : "";
                if (o.ok === true) root.now = o; else poll.running = true;
            }
        }
    }
    Timer { interval: root.job === "get" ? 1500 : 6000; repeat: true; running: root.wanted && !root.busy; onTriggered: poll.running = true }
}
