import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

// Settings > Language and time: the automatic clock. The root service (privos-timesync, see branding/clock/DESIGN.md) writes what it
// is doing to /run/privos/timesync/state.json (everybody may read it, so this card also shows it in the Private session); the switch and
// "Check now" go through the root helper (privos-clock), which only the normal session has.
SetCard {
    id: card
    title: I18n.tr("Automatic clock")
    hint: I18n.tr("Sets the clock with the help of Tor, never with the network time protocol. It reads the signed list of the Tor network first and then asks a few onion services for the exact second.")
    visible: card.available && (card.helper || card.info !== null || card.stale)

    property bool helper: false             // the root helper answers: the switch and "Check now" work
    property bool available: true           // the automatic clock is installed (the helper says so; without a helper we cannot know)
    property string auto: "auto"            // the setting: auto | on | off
    property bool gateway: false            // the Tor gateway has the clock here: nothing to switch
    property var info: null                 // what the service wrote (null: nothing, or too old)
    property bool stale: false              // a file is there but the service has not written for a while
    property bool busy: false
    property string asked: ""
    property string payload: ""
    property string message: ""
    property bool bad: false

    SystemClock { id: tick; precision: SystemClock.Minutes }

    // ---------------------------------------------------------------- what the service says
    FileView {
        id: stateFile
        path: "/run/privos/timesync/state.json"
        printErrors: false
        watchChanges: true
        onFileChanged: reload()
        onLoaded: card.parse(text())
        onLoadFailed: { card.info = null; card.stale = false; }
    }
    Timer { interval: 10000; running: true; repeat: true; onTriggered: stateFile.reload() }
    function parse(t) {
        let o = null;
        try { o = JSON.parse(t); } catch (e) { o = null; }
        if (o === null || typeof o !== "object" || o.v !== 1) { info = null; stale = false; return; }
        const fresh = Math.abs(Date.now() / 1000 - o.updated) < 240;
        info = fresh ? o : null;
        stale = !fresh;
        if (fresh && o.why === "gateway") gateway = true;
    }

    // ---------------------------------------------------------------- the helper (the setting, "Check now")
    Process {
        id: cs
        command: ["privos-clock", "raw"]
        stdinEnabled: true
        onStarted: { write(card.payload + "\n"); card.payload = ""; }
        stdout: StdioCollector { onStreamFinished: card.answered(text) }
    }
    function request(req, what) {
        if (busy) return;
        busy = true;
        asked = what;
        payload = JSON.stringify(req);
        cs.running = true;
    }
    function answered(text) {
        let o = null;
        try { o = JSON.parse(text.trim()); } catch (e) { o = null; }
        busy = false;
        const what = asked;
        if (o !== null && o.ok === true) {
            helper = true;
            if (what === "status") {
                available = o.sync !== undefined && o.sync.available === true;
                if (available) { auto = o.sync.auto; gateway = o.sync.why === "gateway"; }
            } else if (what === "auto") {
                bad = false;
                message = "";
                auto = o.auto;
                stateFile.reload();
                refresh.start();
            } else if (what === "sync") {
                bad = false;
                message = "";
                refresh.start();
            }
            return;
        }
        if (what === "status") { helper = false; return; }
        bad = true;
        const code = o !== null ? (o.error ?? "error") : "no-service";
        message = code === "gateway" ? I18n.tr("Not used here: the Tor gateway has the clock.")
            : code === "auto-off" ? I18n.tr("Off. The clock is only set by hand.")
            : code === "no-daemon" ? I18n.tr("The sync service does not answer.")
            : code === "no-service" || code === "denied" ? I18n.tr("The clock can only be set in the normal session.")
            : I18n.tr("Something went wrong.");
    }
    Timer { id: refresh; interval: 1500; onTriggered: { stateFile.reload(); card.request({ op: "status" }, "status"); } }
    Component.onCompleted: request({ op: "status" }, "status")

    // ---------------------------------------------------------------- the words
    function span(s) {
        s = Math.abs(Math.round(s));
        if (s < 90) return I18n.tr("%1 s").replace("%1", s);
        if (s < 5400) return I18n.tr("%1 min").replace("%1", Math.round(s / 60));
        if (s < 172800) return I18n.tr("%1 h").replace("%1", (s / 3600).toFixed(1).replace(".", I18n.lang === "de" ? "," : "."));
        return I18n.tr("%1 days").replace("%1", Math.round(s / 86400));
    }
    function outcome(last) {
        const o = last.outcome;
        if (o === "ok-set") return I18n.tr("the clock was corrected by %1").replace("%1", span(last.offset ?? 0));
        if (o === "ok-unchanged") return I18n.tr("the clock is right");
        if (o === "ok-pending") return I18n.tr("a big difference was seen once, checking again");
        if (o === "rough-set") return I18n.tr("the clock was far off and was set from the Tor network; it can still be off by about an hour until the next check");
        if (o === "no-sources") return I18n.tr("no time sources are set");
        if (o === "too-few") return I18n.tr("too few time sources answered");
        if (o === "disagree") return I18n.tr("the time sources do not agree");
        if (o === "out-of-window") return I18n.tr("the sources say a time the Tor network does not allow; ignored");
        if (o === "before-floor") return I18n.tr("the sources say a time before the last known time; ignored");
        if (o === "step-too-large") return I18n.tr("the clock is off by more than a day and a half");
        if (o === "clock-changed") return I18n.tr("the clock was changed meanwhile");
        if (o === "probe-failed") return I18n.tr("the time could not be found through Tor");
        if (o === "probe-unavailable") return I18n.tr("the helper that finds the time through Tor is missing");
        if (o === "probe-stale") return I18n.tr("Tor offered only an older list than the one already known; ignored");
        if (o === "no-tor" || o === "tor-not-ready") return I18n.tr("Tor is not connected yet");
        return I18n.tr("something went wrong");
    }
    readonly property string statusText: {
        const now = tick.date.getTime() / 1000;
        if (card.gateway) return I18n.tr("Not used here: the Tor gateway has the clock.");
        if (card.auto === "off" || (card.info && card.info.enabled === false)) return I18n.tr("Off. The clock is only set by hand.");
        if (card.info === null) return card.stale ? I18n.tr("The sync service does not answer.") : I18n.tr("Starting ...");
        const st = card.info;
        if (st.phase === "probing") return I18n.tr("Looking for the time through Tor. This can take a few minutes.");
        if (st.phase === "syncing") return I18n.tr("Asking the time sources ...");
        if (st.tor === "off") return I18n.tr("Tor is not running.");
        if (st.last === null || st.last === undefined) return st.tor === "starting" ? I18n.tr("Waiting for Tor to connect ...") : I18n.tr("Waiting for the first check ...");
        let t = I18n.tr("Last check %1 ago: %2").replace("%1", span(now - st.last.at)).replace("%2", outcome(st.last)) + ".";
        if (st.tor === "starting") t += " " + I18n.tr("Waiting for Tor to connect ...");
        else if (st.next) t += " " + I18n.tr("Next check in about %1.").replace("%1", span(Math.max(0, st.next - now)));
        return t;
    }
    readonly property bool needsYou: !!(card.info !== null && card.info.last && (card.info.last.outcome === "step-too-large"
                                     || (card.info.last.outcome === "probe-failed" && card.info.verified !== true)))

    SetRow {
        title: I18n.tr("Set the clock automatically")
        hint: I18n.tr("Where Tor runs on this computer. Behind the Tor gateway the gateway has the clock.")
        SetSwitch {
            checked: card.auto !== "off" && !card.gateway
            enabled: card.helper && !card.busy && !card.gateway
            onToggled: value => { card.message = ""; card.request({ op: "auto", mode: value ? "on" : "off" }, "auto"); }
        }
    }
    T {
        visible: card.statusText !== ""
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Theme.sub
        text: card.statusText
    }
    T {
        visible: card.needsYou
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Theme.amber
        text: I18n.tr("Set the clock by hand in the Clock card above.")
    }
    T {
        visible: card.info !== null && card.info.hint === "rtc-local"
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Theme.amber
        text: I18n.tr("The clock was off by whole hours. If Windows is installed on this computer, switch on \"Hardware clock in local time\" in the Clock card above.")
    }
    GwButton {
        visible: card.helper && !card.gateway && card.auto !== "off"
        Layout.alignment: Qt.AlignLeft
        label: I18n.tr("Check now")
        tint: Theme.accent
        opacity: card.busy || card.info === null ? 0.4 : 1
        onClicked: if (!card.busy && card.info !== null) { card.message = ""; card.request({ op: "sync" }, "sync"); }
    }
    T {
        visible: !card.helper
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Theme.sub
        text: I18n.tr("The clock can only be set in the normal session.")
    }
    T {
        visible: card.message !== ""
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: card.bad ? Theme.red : Theme.green
        text: card.message
    }
}
