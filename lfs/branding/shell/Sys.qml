pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// What the bar shows about the machine (Tor / gateway mode, RAM), refreshed every few seconds. One poll for all bars.
// (Not called "Status": Quickshell.Services.SystemTray has an enum of that name, which hides a singleton called Status.)
Singleton {
    id: root

    property string netMode: "?"
    property bool torUp: false               // the service runs; that alone does not mean that it is connected:
    property string torState: ""             // "connecting", "ready" or "offline" (branding/tor/torstate.c writes it); "": not known
    property int torPercent: 0
    property string vpnServer: ""            // its name
    readonly property bool vpnMullvad: /^[a-z]{2}-[a-z]{3}-wg-/.test(vpnServer)       // (the names of Mullvad's servers look like that)
    property string vpn: ""                  // a VPN in front of Tor: "on"; "broken": its settings are damaged, nothing gets out; "": none
    property int memUsed: 0
    property int memTotal: 0
    property int batteryPercent: -1          // -1: this computer has no battery
    property string batteryState: ""         // charging, discharging, full or unknown
    property bool canSuspend: false          // the kernel can sleep to RAM (a VM often cannot)

    readonly property bool hasBattery: batteryPercent >= 0
    readonly property bool batteryLow: hasBattery && batteryState === "discharging" && batteryPercent <= 15
    // the symbol for the bar and Settings: the level in tens, the plug while charging, an alert when nearly empty
    readonly property string batteryIcon: {
        if (!hasBattery) return "";
        const i = Math.max(0, Math.min(10, Math.round(batteryPercent / 10)));
        if (batteryState === "charging") return Theme.iconBatteryCharging[i];
        if (batteryState === "full") return Theme.iconBatteryCharging[10];
        if (batteryState === "unknown") return Theme.iconBatteryUnknown;
        return batteryPercent <= 10 ? Theme.iconBatteryAlert : Theme.iconBattery[i];
    }

    // green only when Tor has a connection; amber while it is on its way or has lost it (nothing gets out then: the firewall sees to that)
    readonly property bool netOk: netMode === "gateway" || (torUp && torState === "ready")
    readonly property bool netWait: netMode !== "gateway" && torUp && torState !== "ready"
    readonly property color netColor: netOk ? Theme.green : netWait ? Theme.amber : Theme.red
    readonly property string netText: {
        if (netMode === "gateway") return "gateway";
        if (vpn === "broken") return "VPN ?";
        if (!torUp) return netMode === "?" ? "?" : "no Tor";
        if (torState === "ready") return "Tor";
        if (torState === "offline") return "Tor offline";
        return torState === "connecting" && torPercent < 100 ? "Tor " + torPercent + " %" : "Tor …";
    }

    Process {
        id: stat
        command: ["sh", "-c", "cat /run/privos/mode 2>/dev/null || echo '?'; systemctl is-active tor 2>/dev/null || true; awk '/^MemTotal/{t=$2} /^MemAvailable/{a=$2} END{print int((t-a)/1024), int(t/1024)}' /proc/meminfo; privos-battery 2>/dev/null || echo none; grep -qE 'mem|freeze' /sys/power/state 2>/dev/null && echo yes || echo no; head -c 40 /run/privos-tor/state 2>/dev/null || echo -; head -n 2 /run/privos/vpn 2>/dev/null || echo -"]
        stdout: StdioCollector {
            onStreamFinished: {
                const l = text.trim().split("\n");
                root.netMode = l[0] ?? "?";
                root.torUp = (l[1] ?? "") === "active";
                const m = (l[2] ?? "0 0").split(" ");
                root.memUsed = parseInt(m[0]);
                root.memTotal = parseInt(m[1]);
                const b = (l[3] ?? "none").split(" ");
                root.batteryPercent = isNaN(parseInt(b[0])) ? -1 : parseInt(b[0]);
                root.batteryState = root.batteryPercent < 0 ? "" : (b[1] ?? "unknown");
                root.canSuspend = (l[4] ?? "no") === "yes";
                const t = (l[5] ?? "-").split(" ");
                root.torPercent = parseInt(t[1]) || 0;
                root.torState = ["connecting", "ready", "offline"].indexOf(t[0]) >= 0 ? t[0] : "";
                root.vpn = ["on", "broken"].indexOf(l[6] ?? "") >= 0 ? l[6] : "";
                root.vpnServer = root.vpn === "on" ? l[7] ?? "" : "";
            }
        }
    }
    Timer {
        interval: 5000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: stat.running = true
    }
}
