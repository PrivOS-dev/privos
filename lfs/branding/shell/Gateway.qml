pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// State and actions of the Gateway desktop: Tor (status, circuits, bridges, new identity, log). Everything comes from the root handler through
// /usr/lib/privos/gateway-client (group gatewayctl): the shell runs as the desktop user and can ask for nothing but the handler's fixed operations.
Singleton {
    id: root

    readonly property string client: "/usr/lib/privos/gateway-client"
    readonly property bool active: Role.gateway
    property bool ready: false           // got a status at least once
    property bool offline: false         // the handler does not answer
    property var st: ({})

    readonly property var tor: st.tor ?? ({})
    readonly property bool torRunning: tor.running ?? false
    readonly property int progress: tor.progress ?? 0
    readonly property bool established: tor.established ?? false
    readonly property int circuits: tor.circuits ?? 0
    readonly property int streams: tor.streams ?? 0
    readonly property var uplink: st.uplink ?? null
    readonly property bool firewall: st.firewall ?? false
    readonly property string torState: tor.state ?? ""           // "connecting", "ready" or "offline" (branding/tor/torstate.c); "": not known
    readonly property bool online: active && torRunning && established && (torState === "ready" || torState === "")
    readonly property string phase: !active ? "none" : offline ? "offline" : !ready ? "wait" : !torRunning ? "down" : torState === "offline" ? "cut" : online ? "online" : "connecting"

    // traffic through Tor in bytes per second (from the counters of two polls)
    property real downRate: 0
    property real upRate: 0
    property real _lastRead: -1
    property real _lastWritten: -1
    property real _lastAt: 0

    property string message: ""          // answer of the last Tor action
    property bool messageBad: false
    property var bridges: []
    property string logText: ""
    property var circuitList: []

    function onStatus(text) {
        let o = null;
        try { o = JSON.parse(text.trim()); } catch (e) { o = null; }
        if (!o || !o.ok) { offline = true; return; }
        offline = false;
        const now = Date.now();
        if (o.tor && o.tor.running && _lastRead >= 0 && now > _lastAt) {
            const dt = (now - _lastAt) / 1000;
            downRate = Math.max(0, (o.tor.read - _lastRead) / dt);
            upRate = Math.max(0, (o.tor.written - _lastWritten) / dt);
        }
        _lastRead = o.tor && o.tor.running ? o.tor.read : -1;
        _lastWritten = o.tor && o.tor.running ? o.tor.written : -1;
        _lastAt = now;
        st = o;
        ready = true;
    }

    function say(text, bad) { message = text; messageBad = bad; clearMsg.restart(); }
    function reasonOf(err, detail) {
        const m = {
            "no-tor": "Tor does not answer", "too-soon": "wait a few seconds", "no-service": "gateway service not running",
            "invalid-bridge": "not a valid bridge line", "no-transport": "this bridge type needs a program that is not installed",
            "not-gateway": "this is not a Gateway session", "restart-failed": "restart failed",
            "bad-request": "failed"
        };
        if (err === "failed" && detail) return detail;
        return I18n.tr(m[err] ?? "failed");
    }
    function newIdentity() { act.run(["newnym"], "New identity: new circuits for new connections"); }
    function restartTor() { act.run(["restart-tor"], "Tor is restarting"); }
    function applyBridges(text) {
        const lines = text.split("\n").map(l => l.trim()).filter(l => l !== "");
        act.run(["bridges-set"].concat(lines), lines.length ? "Bridges saved" : "Bridges removed");
    }
    function clearBridges() { act.run(["bridges-clear"], "Bridges removed"); }
    function loadBridges() { getBridges.running = true; }
    function loadLog() { getLog.running = true; }

    // ---- Tor
    Process {
        id: poll
        command: [root.client, "status"]
        stdout: StdioCollector { onStreamFinished: root.onStatus(text) }
    }
    Timer {
        interval: 2000
        repeat: true
        running: root.active
        triggeredOnStart: true
        onTriggered: poll.running = true
    }

    Process {
        id: circ
        command: [root.client, "circuits"]
        stdout: StdioCollector {
            onStreamFinished: {
                try { const o = JSON.parse(text.trim()); if (o.ok) root.circuitList = o.circuits; } catch (e) {}
            }
        }
    }
    Timer {
        interval: 5000
        repeat: true
        running: root.active
        triggeredOnStart: true
        onTriggered: circ.running = true
    }

    Process {
        id: act
        property string okText: ""
        function run(args, ok) {
            okText = ok;
            command = [root.client].concat(args);
            running = true;
        }
        stdout: StdioCollector {
            onStreamFinished: {
                let o = null;
                try { o = JSON.parse(text.trim()); } catch (e) { o = null; }
                if (o && o.ok) { root.say(I18n.tr(act.okText), false); if (o.lines) root.bridges = o.lines; poll.running = true; }
                else root.say(root.reasonOf(o ? o.error : "no-service", ""), true);
            }
        }
    }
    Process {
        id: getBridges
        command: [root.client, "bridges-get"]
        stdout: StdioCollector {
            onStreamFinished: {
                try { const o = JSON.parse(text.trim()); if (o.ok) root.bridges = o.lines; } catch (e) {}
            }
        }
    }
    Process {
        id: getLog
        command: [root.client, "log"]
        stdout: StdioCollector {
            onStreamFinished: {
                try { const o = JSON.parse(text.trim()); if (o.ok) root.logText = o.log; } catch (e) {}
            }
        }
    }
    Timer { id: clearMsg; interval: 6000; onTriggered: root.message = "" }
}
