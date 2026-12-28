pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// The browser and the apps get their new versions by themselves (docs/UPDATE.md, "The browser and the apps"). For the browser the root side does everything,
// /usr/lib/privos/zenup: it says in /run/privos/zenup.json how far it is, and takes wishes on a socket. For the apps this shell starts `privos-flatpak auto` now
// and then, as the user whose apps they are; that one knows by itself whether it is time. One switch for both, and it is on from the start.
Singleton {
    id: root

    property var zen: ({})                  // {auto, image, version, waiting, before, left, news, looked, error, bad, why, job, next, have, size, speed}
    property var apps: ({})                 // {at, ok, names, others, updated, held: [{id, ref, name, more: [permission]}], error}
    readonly property bool known: (zen.version ?? "") !== ""
    readonly property bool may: known && !Role.priv
    readonly property bool on: zen.auto === true
    readonly property string job: zen.job ?? ""             // "look", "get" or "check": that runs right now for the browser
    readonly property bool working: job !== "" || asked || tool.running
    readonly property var held: (apps.held ?? []).filter(h => done.indexOf(h.ref) < 0)          // apps whose new version wants to do more
    property var done: []                   // what the Apps window has updated since the list was made
    property bool asked: false              // somebody has pressed "Look now" a moment ago
    property string message: ""

    function name(version) { return "Zen " + version; }

    // why the last look for a browser brought nothing, in words
    readonly property string trouble: {
        switch (zen.error ?? "") {
        case "": return "";
        case "no-net": return I18n.tr("GitHub could not be reached through Tor. PrivOS tries again later.");
        case "busy": return I18n.tr("GitHub has had too many questions from this Tor exit. PrivOS tries again later.");
        case "damaged": return I18n.tr("The browser that was loaded is not the one that GitHub describes. It was thrown away.");
        case "room": return I18n.tr("Not enough room on the disk for a new browser.");
        case "start": case "settings": return "";                       // (see refused)
        case "answer": return I18n.tr("The answer makes no sense to this version of PrivOS.");
        default: return I18n.tr("Something went wrong.");
        }
    }
    readonly property string refused: (zen.bad ?? "") === "" ? "" : why(zen.why ?? "").arg(name(zen.bad))
    function why(code) {
        return code === "start" ? I18n.tr("%1 is not used: it does not run here. The version you have stays.")
            : code === "settings" ? I18n.tr("%1 is not used: it does not keep to the settings of PrivOS that protect you. The version you have stays.")
            : I18n.tr("%1 is not used: something is wrong with the file. The version you have stays.");
    }

    // ---- wishes
    function look() {
        if (!may || working) return;
        asked = true;
        settle.restart();
        ask({ do: "look" });
        tool.start(true);
    }
    function ask(req) {
        message = "";
        sock.next += JSON.stringify(req) + "\n";
        if (sock.connected) sock.go();
        else sock.connected = true;
    }
    Timer { id: settle; interval: 5000; onTriggered: root.asked = false }     // (until the root side has said that it is at work)
    Socket {
        id: sock
        path: "/run/privos/zenup.sock"
        property string next: ""
        function go() { write(next); flush(); next = ""; }
        onConnectedChanged: if (connected && next !== "") go()
        onError: { next = ""; root.message = I18n.tr("Something went wrong."); }
        parser: SplitParser {
            onRead: line => {
                try { if (JSON.parse(line).ok !== true) root.message = I18n.tr("Something went wrong."); } catch (e) { return; }
                if (sock.next === "") sock.connected = false;
            }
        }
    }

    // ---- the browser
    FileView {
        id: file
        path: "/run/privos/zenup.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: {
            try { root.zen = JSON.parse(text()); } catch (e) { return; }      // (it is just being written)
            if (root.job !== "") root.asked = false;
            root.tellLater.restart();
        }
    }
    // it is said once for every version (not to the guest of the Private session, whose memory ends with it)
    readonly property Timer tellLater: Timer {
        interval: 3000
        onTriggered: {
            if (Role.priv) return;
            const news = root.zen.news ?? "", bad = root.zen.bad ?? "";
            if (news !== "" && Prefs.get("browserTold", "") !== news) {
                Prefs.set("browserTold", news);
                Graphics.say(I18n.tr("%1 is here").arg(root.name(news)), I18n.tr("The browser has a new version. It is used from its next start on."));
            }
            if (bad !== "" && Prefs.get("browserRefused", "") !== bad) {
                Prefs.set("browserRefused", bad);
                Graphics.say(I18n.tr("A new browser is not used"), root.refused);
            }
        }
    }

    // ---- the apps
    FileView {
        id: state
        path: (Quickshell.env("XDG_STATE_HOME") || (Quickshell.env("HOME") ?? "") + "/.local/state") + "/privos/app-updates.json"
        printErrors: false                  // (nothing was ever updated: there is no such file)
        onLoaded: {
            try { root.apps = JSON.parse(text()); } catch (e) { return; }
            root.done = [];
        }
    }
    Process {
        id: tool
        function start(now) {
            if (running) return;
            command = ["nice", "-n", "10", "privos-flatpak", "auto"].concat(now ? ["--now"] : []);
            running = true;
        }
        stdout: StdioCollector {
            onStreamFinished: {
                let o = null;
                try { o = JSON.parse(text); } catch (e) {}
                if (o === null) return;                                       // (it was not time yet)
                state.reload();
                if (o.updated.length > 0) Graphics.say(I18n.tr("Apps are updated"), o.updated.join(", ") + ". " + I18n.tr("The new versions are used from their next start on."));
                if (o.held.length > 0) Graphics.say(I18n.tr("Waiting for your yes: %1").arg(o.held.join(", ")), I18n.tr("The new version wants to do more than the one you have. PrivOS Apps > Updates shows what."));
            }
        }
    }
    Timer {
        property bool first: true
        interval: first ? 4 * 60000 : 30 * 60000
        repeat: true
        running: root.may && root.on
        onTriggered: { first = false; tool.start(false); }
    }
    function waits(ref) { return held.some(h => h.ref === ref); }
    function updated(ref) { done = done.concat([ref]); }                       // (the Apps window has done it, after a yes)
    function start() {}                                                       // (shell.qml: a singleton lives as soon as somebody calls it)
}
