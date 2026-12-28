pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// A VPN in front of Tor as Settings > VPN shows it. Everything goes through privos-vpn, which asks the root helper behind it (and Mullvad,
// through Tor). The account number and root's password are sent to it on standard input, never on a command line, and are kept nowhere.
// The bar does not ask here: Sys reads the small file /run/privos/vpn.
Singleton {
    id: root

    readonly property string client: "/usr/bin/privos-vpn"

    // ---- what is set (asked only while the page is open)
    property bool wanted: false             // the page is open
    property bool asked: false              // there has been an answer
    property bool access: false             // the helper answers: this session may change the VPN
    property string mode: ""                // "gateway": behind a gateway VM, the VPN belongs there
    property bool set: false
    property bool on: false
    property string name: ""
    property string place: ""
    property string dns: ""
    property var hops: []                   // several servers in a row: those before the last one ("name"), [{ name, place, tunnel }], tunnel: the number of its tunnel
    property int chosenPort: 0              // of the first server, when somebody has chosen it
    property string daita: ""               // "": off. "off": it comes with the VPN. "asking", "on", "silent", "refused", "broken"
    property real extra: 0                  // the bytes that are only there because of DAITA
    property string until: ""               // Mullvad: the day the account was paid to when it was set up
    property var ages: []                   // seconds since the server at the end of each tunnel last answered, the outermost tunnel first; -1: never
    readonly property int age: ages.length > 0 ? ages[ages.length - 1] : -1
    property real rx: 0
    property real tx: 0
    // what Mullvad's name server blocks is in its address (branding/vpn/client.py); null: this is not Mullvad's
    readonly property var kinds: ["ads", "trackers", "malware", "adult", "gambling", "social"]
    readonly property var blocks: {
        if (dns === "10.64.0.1") return [];
        const m = /^100\.64\.0\.(\d{1,2})$/.exec(dns);
        return m && +m[1] > 0 && +m[1] < 64 ? kinds.filter((k, i) => +m[1] & (1 << i)) : null;
    }
    readonly property bool mullvad: set && blocks !== null
    readonly property var route: set ? hops.concat([{ name: name, place: place, tunnel: Math.max(0, ages.length - 1) }]) : []        // every server, in the order of the way
    function answers(tunnel) { return on && ages[tunnel] >= 0 && ages[tunnel] <= 200; }
    readonly property bool alive: on && age >= 0 && age <= 200
    readonly property var quiet: {          // the server that does not answer (when one is silent, those behind it are too)
        const t = ages.findIndex((a, i) => !answers(i));
        return t < 0 ? null : { name: route.filter(r => r.tunnel === t).pop()?.name ?? name, age: ages[t] };
    }

    property var places: []                 // Mullvad's: [{ country, city, servers }], after loadPlaces()
    property var servers: []                // ... [{ name, country, city, own, daita }]
    property var ports: []                  // ... the ports they listen on: [[first, last], ...]
    property bool loading: false
    property var files: []                  // WireGuard files in the home folder

    // ---- a request that is on its way, and how the last one ended
    property bool busy: false
    property string busyWhat: ""
    property string message: ""
    property bool messageBad: false
    signal applied()

    readonly property string stateText: !set ? I18n.tr("No VPN is set up. Tor connects directly.")
        : !on ? I18n.tr("Off. Tor connects directly.")
        : daita === "refused" ? I18n.tr("On, but the first server gives no DAITA. Nothing gets out: choose another one, or switch DAITA off.")
        : daita === "broken" ? I18n.tr("On, but DAITA does not work. Nothing gets out.")
        : quiet === null ? I18n.tr("On. Tor connects through it.")
        : daita === "asking" ? I18n.tr("On. The first server is asked for DAITA; until it answers, nothing gets out.")
        : quiet.age < 0 ? I18n.tr("On, but the server %1 has not answered yet. Until it does, nothing gets out.").arg(quiet.name)
        : I18n.tr("On, but the server %1 has not answered for %2 minutes. Nothing gets out until it does.").arg(quiet.name).arg(Math.floor(quiet.age / 60))

    function reasonOf(code) {
        switch (code) {
        case "bad-password": return I18n.tr("That is not root's password.");
        case "locked": return I18n.tr("Too many wrong passwords. Wait a minute.");
        case "no-root-password": return I18n.tr("Root has no password yet.");
        case "no-net": return I18n.tr("Mullvad could not be reached through Tor. Is Tor connected?");
        case "account": return I18n.tr("Mullvad does not know this account number.");
        case "number": return I18n.tr("An account number has 16 digits.");
        case "devices": return I18n.tr("This Mullvad account already has five devices. Remove one on mullvad.net.");
        case "answer": return I18n.tr("Mullvad gave an answer PrivOS does not understand. A WireGuard file from mullvad.net works too, see below.");
        case "no-place": return I18n.tr("There is no server in that place.");
        case "no-daita": return I18n.tr("No server in the first place has DAITA.");
        case "too-many": return I18n.tr("So many servers do not fit behind each other.");
        case "not-set": return I18n.tr("No VPN is set up. Tor connects directly.");
        case "port-range": return I18n.tr("Mullvad does not use this port.");
        case "no-time": return I18n.tr("This Mullvad account has no time left.");
        case "not-mullvad": case "no-block": return I18n.tr("This VPN is not from Mullvad.");
        case "no-file": return I18n.tr("The file cannot be read.");
        case "not-wireguard": return I18n.tr("That is not a WireGuard file with one server.");
        case "split": return I18n.tr("This VPN does not carry everything (AllowedIPs has no 0.0.0.0/0).");
        case "no-host": return I18n.tr("The name of the server in the file cannot be found.");
        case "bad-endpoint": case "bad-address": case "bad-dns": case "bad-key": case "bad-port": case "bad-name":
            return I18n.tr("Something in the file is not valid.") + " (" + code.slice(4) + ")";
        case "no-service": case "forbidden": return I18n.tr("The VPN can only be changed in the normal session.");
        case "gateway": return I18n.tr("Behind a gateway VM the VPN belongs into that VM.");
        default: return I18n.tr("Something went wrong.");
        }
    }
    function parse(text) {
        try {
            const o = JSON.parse(text.trim());
            return o !== null && typeof o === "object" ? o : null;
        } catch (e) { return null; }
    }

    // what: "on", "off", "forget", "mullvad", "server" or "import"; args: the place and the options, or the file; secrets: the lines the program reads;
    // wish: what is remembered of the choice for Mullvad's server when it worked
    function run(what, args, secrets, wish) {
        if (busy) return;
        busy = true;
        message = "";
        busyWhat = what === "mullvad" ? I18n.tr("Asking Mullvad through Tor. This can take a minute ...") : I18n.tr("Working ...");
        act.what = what;
        act.wish = wish ?? null;
        act.payload = secrets.join("\n") + "\n";
        act.command = [client, what].concat(args, ["--json"]);
        act.running = true;
    }
    function loadPlaces() {
        if (loading) return;
        loading = true;
        message = "";
        list.quiet = false;
        list.command = [client, "places", "--json"];
        list.running = true;
    }
    function refresh() { poll.running = true; }

    onWantedChanged: if (wanted) {
        message = "";
        refresh();
        find.running = true;
        if (places.length === 0 && !loading) { list.quiet = true; list.command = [client, "places", "--json", "--cached"]; list.running = true; }      // (what is on the disk: nobody is asked)
    }

    Process {
        id: poll
        command: [root.client, "status", "--json"]
        stdout: StdioCollector {
            onStreamFinished: {
                const o = root.parse(text);
                root.asked = true;
                root.access = o !== null && o.ok === true;
                if (!root.access) { root.set = false; root.on = false; return; }
                root.mode = o.mode ?? "";
                root.set = o.set === true;
                root.on = root.set && o.on === true;
                root.name = o.name ?? "";
                root.place = o.place ?? "";
                root.dns = o.dns ?? "";
                root.chosenPort = o.chosen_port ?? 0;
                root.daita = o.daita ?? "";
                root.extra = o.extra ?? 0;
                root.until = o.until ?? "";
                if (JSON.stringify(root.hops) !== JSON.stringify(o.hops ?? [])) root.hops = o.hops ?? [];
                root.ages = (o.tunnels ?? []).map(t => t > 0 ? Math.max(0, o.now - t) : -1);
                root.rx = o.rx ?? 0;
                root.tx = o.tx ?? 0;
            }
        }
    }
    Process {
        id: act
        property string what: ""
        property var wish: null
        property string payload: ""
        stdinEnabled: true
        onStarted: { write(payload); payload = ""; }
        stdout: StdioCollector {
            onStreamFinished: {
                const o = root.parse(text);
                root.busy = false;
                root.messageBad = o === null || o.ok !== true;
                root.message = root.messageBad ? root.reasonOf(o !== null ? (o.error ?? "") : "")
                    : act.what === "off" ? I18n.tr("The VPN is off.")
                    : act.what === "forget" ? I18n.tr("The settings are deleted.")
                    : I18n.tr("The VPN is on. Tor is connecting through it.");
                if (!root.messageBad && act.wish !== null) Prefs.set("mullvad", act.wish);
                if (!root.messageBad) root.applied();
                root.refresh();
            }
        }
    }
    Process {
        id: list
        property bool quiet: false
        stdout: StdioCollector {
            onStreamFinished: {
                const o = root.parse(text);
                root.loading = false;
                if (o !== null && o.ok === true) { root.servers = o.servers ?? []; root.ports = o.ports ?? []; root.places = o.places; }
                else if (!list.quiet) { root.messageBad = true; root.message = root.reasonOf(o !== null ? (o.error ?? "") : ""); }
            }
        }
    }
    Process {
        id: find
        command: ["sh", "-c", "find \"$HOME\" -maxdepth 2 -type f -name '*.conf' -size -20k -exec grep -l '^\\[Interface\\]' {} + 2>/dev/null | sort | head -n 30"]
        stdout: StdioCollector { onStreamFinished: root.files = text.split("\n").filter(l => l !== "") }
    }
    Timer { interval: 200000; running: root.busy; onTriggered: root.busy = false }      // never stuck
    Timer { interval: 4000; running: root.wanted; repeat: true; onTriggered: root.refresh() }
}
