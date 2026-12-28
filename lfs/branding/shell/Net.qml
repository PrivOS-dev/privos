pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// What the apps may do in the network (Settings > Apps, the net watcher): everything goes through Tor, an app can use the VPN instead, or have
// no internet at all. Everything goes through privos-net, which asks the root helper behind it (branding/apps). root's password, which only the
// VPN needs, is sent to it on standard input and kept nowhere.
Singleton {
    id: root

    readonly property string client: "/usr/bin/privos-net"

    property bool asked: false              // there has been an answer
    property bool access: false             // the helper answers: this session may change something (not the Private one)
    property string mode: ""                // "gateway": behind a gateway VM everything goes through that VM
    property var rules: ({})                // id -> { net: "tor" | "vpn", blocked: bool }
    property var running: ({})              // id -> how many

    property bool busy: false
    property string message: ""

    readonly property var viaVpn: Object.keys(rules).filter(id => way(id) === "vpn")
    function way(id) { const r = rules[id]; return !r ? "tor" : r.blocked ? "none" : r.net; }
    readonly property string vpnName: Sys.vpnMullvad ? "Mullvad" : "VPN"

    function reasonOf(code) {
        switch (code) {
        case "bad-password": return I18n.tr("That is not root's password.");
        case "locked": return I18n.tr("Too many wrong passwords. Wait a minute.");
        case "no-root-password": return I18n.tr("Root has no password yet.");
        case "no-service": case "forbidden": return I18n.tr("This can only be changed in the normal session.");
        case "gateway": return I18n.tr("Behind a gateway VM everything goes through that VM.");
        case "unsafe-program": return I18n.tr("Its program can be changed by others than root, so it may not use the VPN.");
        case "terminal": return I18n.tr("Programs in the terminal always go through Tor.");
        case "not-installed": case "unknown-app": return I18n.tr("Its program was not found.");
        default: return I18n.tr("Something went wrong.");
        }
    }

    function refresh() { list.running = true; }
    Process {
        id: list
        command: [root.client, "list", "--json"]
        stdout: StdioCollector {
            onStreamFinished: {
                let o = null;
                try { o = JSON.parse(text.trim()); } catch (e) {}
                root.asked = true;
                root.access = o !== null && o.ok === true;
                if (!root.access) return;
                root.mode = o.mode ?? "";
                root.rules = o.apps ?? {};
                root.running = o.running ?? {};
            }
        }
    }

    // to: "tor", "vpn" (with root's password) or "none"
    function choose(id, to, password) {
        if (busy || way(id) === to) return;
        busy = true;
        message = "";
        const steps = [];
        if (to === "none") steps.push(["block", id]);
        else {
            if ((rules[id]?.net ?? "tor") !== to) steps.push([to, id]);
            if (rules[id]?.blocked) steps.push(["allow", id]);
        }
        act.steps = steps;
        act.secret = password ?? "";
        act.go();
    }
    Process {
        id: act
        property var steps: []
        property string secret: ""
        stdinEnabled: true
        function go() {
            const s = steps[0];
            steps = steps.slice(1);
            command = [root.client].concat(s, ["--json"]);
            running = true;
        }
        onStarted: { write(secret + "\n"); }
        stdout: StdioCollector { id: said }
        onExited: code => {
            let o = null;
            try { o = JSON.parse(said.text.trim()); } catch (e) {}
            if (o && o.ok && steps.length > 0) { Qt.callLater(go); return; }
            secret = "";
            steps = [];
            root.busy = false;
            root.message = o && o.ok ? "" : root.reasonOf(o ? o.error : "");
            root.refresh();
        }
    }
}
