pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// Wi-Fi as the shell shows it: the symbol in the bar and the Wi-Fi card of Settings > Network and Tor. Everything goes through
// privos-wifi (a small root helper behind it: only root may talk to iwd and write the saved passwords). Names and passwords are sent
// to it as JSON on standard input, never on a command line. The Private session is not in the group of the helper: it sees no
// Wi-Fi symbol and the card tells it to change Wi-Fi in the normal session.
Singleton {
    id: root

    readonly property string client: "/usr/bin/privos-wifi"

    // ---- what the computer has and does (the poll fills these in)
    property bool hardware: false           // there is a Wi-Fi device (a card, or a USB stick)
    property bool access: false             // the helper answers: this session may change Wi-Fi
    property bool powered: false
    property string rfkill: "none"          // "hard": a switch on the computer has turned Wi-Fi off, "soft": the software switch
    property string state: "unavailable"    // connected, connecting, disconnected, off, ...
    property string ssid: ""                // the network this computer is connected to
    property int signal: 0                  // 0 .. 100
    property var networks: []               // in range, strongest first: [{ ssid, security, bars, known, connected }]
    property var known: []                  // saved networks

    // ---- the Settings page
    property bool wanted: false             // the page is open: ask more often, and for the list of networks
    property bool busy: false               // a request (connect, ...) is on its way
    property string busyWhat: ""
    property string askSsid: ""             // a network that waits for its password (the page shows the password field)
    property string message: ""
    property bool messageBad: false
    property bool searching: false

    readonly property bool online: hardware && access && powered && state === "connected"
    readonly property int bars: barsOf(signal)
    readonly property string icon: !powered ? Theme.iconWifiOff : online ? Theme.iconWifi[bars - 1] : Theme.iconWifiNone
    readonly property string stateText: !access ? ""
        : rfkill === "hard" ? I18n.tr("A switch on the computer has turned Wi-Fi off.")
        : !powered ? I18n.tr("Wi-Fi is off.")
        : state === "connected" ? I18n.tr("Connected to") + " " + ssid
        : state === "connecting" ? I18n.tr("Connecting ...")
        : I18n.tr("Not connected.")

    property string pendingOp: ""
    property string pendingSsid: ""

    function secured(name) {
        for (const n of networks) if (n.ssid === name) return n.security !== "open";
        return true;
    }
    function barsOf(s) { return s >= 75 ? 4 : s >= 50 ? 3 : s >= 25 ? 2 : 1; }
    function parse(line) {
        try {
            const o = JSON.parse((line ?? "").trim());
            return o !== null && typeof o === "object" ? o : null;
        } catch (e) { return null; }
    }
    function reasonOf(code, text) {
        switch (code) {
        case "passphrase-needed": return I18n.tr("This network needs a password.");
        case "bad-passphrase": return I18n.tr("A Wi-Fi password has 8 to 63 characters.");
        case "connect-failed": return I18n.tr("Could not connect. Is the password right?");
        case "busy": return I18n.tr("Wi-Fi is busy, try again in a moment.");
        case "off": return I18n.tr("Wi-Fi is switched off.");
        case "hard-blocked": return I18n.tr("A switch on the computer has turned Wi-Fi off.");
        case "not-found": return I18n.tr("The network is not in range. Search again.");
        case "unsupported": return I18n.tr("Networks with a user name (WPA Enterprise) are not supported yet.");
        case "no-iwd": return I18n.tr("The Wi-Fi service is not running.");
        case "no-device": return I18n.tr("There is no Wi-Fi device.");
        case "no-service": case "denied": return I18n.tr("Wi-Fi can only be changed in the normal session.");
        case "bad-request": return I18n.tr("That network name is not valid.");
        default: return text !== "" ? text : I18n.tr("Something went wrong.");
        }
    }

    function refresh() { poll.running = true; }

    // look for networks: the answer shows in the list a few seconds later
    function search() {
        if (!access || !powered) return;
        Quickshell.execDetached([client, "scan"]);
        searching = true;
        searchEnd.restart();
        later.restart();
    }

    function send(req, op, what, name) {
        if (busy) return;
        busy = true;
        busyWhat = what;
        message = "";
        pendingOp = op;
        pendingSsid = name;
        act.payload = JSON.stringify(req);
        act.running = true;
    }
    function connectTo(name, passphrase, hidden) {
        const req = { op: "connect", ssid: name };
        if (passphrase !== "") req.passphrase = passphrase;
        if (hidden) req.hidden = true;
        send(req, "connect", I18n.tr("Connecting to") + " " + name + " ...", name);
    }
    function disconnectNow() { send({ op: "disconnect" }, "disconnect", "", ""); }
    function forget(name) { send({ op: "forget", ssid: name }, "forget", "", name); }
    function setPowered(on) { send({ op: "radio", on: on }, "radio", "", ""); }

    function answered(text) {
        const o = parse(text);
        const op = pendingOp;
        const name = pendingSsid;
        pendingOp = "";
        pendingSsid = "";
        busy = false;
        busyWhat = "";
        if (o !== null && o.ok === true) {
            messageBad = false;
            message = op === "connect" ? I18n.tr("Connected to") + " " + name : "";
            if (op === "connect") askSsid = "";
            if (op === "radio") { searching = true; searchEnd.restart(); }
        } else {
            const code = o !== null ? (o.error ?? "error") : "no-service";
            // a secured network that does not connect: the password field opens (the saved one may be old)
            if (op === "connect" && (code === "passphrase-needed" || code === "connect-failed") && secured(name)) askSsid = name;
            message = reasonOf(code, o !== null ? (o.message ?? "") : "");
            messageBad = true;
        }
        refresh();
        later.restart();
    }

    function polled(text) {
        const l = text.split("\n");
        hardware = (l[0] ?? "").trim() === "hw";
        const st = hardware ? parse(l[1]) : null;
        access = st !== null && st.ok === true;
        if (!access) {
            powered = false;
            state = "unavailable";
            ssid = "";
            signal = 0;
            if (networks.length > 0) networks = [];
            return;
        }
        powered = st.powered === true;
        rfkill = st.rfkill ?? "none";
        state = st.state ?? "disconnected";
        ssid = st.ssid ?? "";
        signal = st.signal ?? 0;
        if (!powered) {
            if (networks.length > 0) networks = [];
        } else if (wanted) {
            const n = parse(l[2]);
            if (n !== null && n.ok === true) {
                // only what the page shows: the strength in four steps, so that a list that did not really change is not rebuilt
                const list = (n.networks ?? []).slice(0, 24).map(x => ({ ssid: x.ssid, security: x.security, bars: barsOf(x.signal), known: x.known === true, connected: x.connected === true }));
                if (JSON.stringify(list) !== JSON.stringify(networks)) networks = list;
            }
        }
        if (wanted) {
            const k = parse(l[3]);
            if (k !== null && k.ok === true) known = k.known ?? [];
        }
    }

    onWantedChanged: if (wanted) { refresh(); search(); }

    Process {
        id: poll
        command: ["sh", "-c", "[ -n \"$(ls /sys/class/ieee80211 2>/dev/null)\" ] || { echo nohw; exit 0; }; echo hw; "
                  + root.client + " status --json 2>/dev/null"
                  + (root.wanted ? "; " + root.client + " list --json 2>/dev/null; " + root.client + " saved --json 2>/dev/null" : "") + "; true"]
        stdout: StdioCollector { onStreamFinished: root.polled(text) }
    }
    Process {
        id: act
        property string payload: ""
        command: [root.client, "raw"]
        stdinEnabled: true
        onStarted: { write(payload + "\n"); payload = ""; }
        stdout: StdioCollector { onStreamFinished: root.answered(text) }
    }
    Timer { id: later; interval: 2500; onTriggered: root.refresh() }
    Timer { id: searchEnd; interval: 6000; onTriggered: { root.searching = false; root.refresh(); } }
    Timer { interval: 100000; running: root.busy; onTriggered: root.busy = false }      // never stuck
    Timer {
        interval: root.wanted ? 3000 : 10000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }
}
