pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// What this machine is, for Settings > System and for the summary on the empty desktop. Asked only while somebody shows it (watchers).
Singleton {
    id: root

    property var info: ({})             // os, version, kernel, host, up, cpu, ram, disk, tor, user
    property int watchers: 0

    function uptime(sec) {
        const s = parseInt(sec);
        if (isNaN(s)) return "";
        const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
        return (d > 0 ? d + " d " : "") + (h > 0 || d > 0 ? h + " h " : "") + m + " min";
    }

    Process {
        id: collect
        command: ["sh", "-c", `
            echo "os=$(. /etc/os-release 2>/dev/null; echo "$PRETTY_NAME")"
            echo "kernel=$(uname -r)"
            echo "host=$(cat /proc/sys/kernel/hostname)"
            echo "up=$(cut -d. -f1 /proc/uptime)"
            echo "cpu=$(sed -n 's/^model name[^:]*: *//p' /proc/cpuinfo | head -n1) ($(nproc))"
            echo "ram=$(awk '/^MemTotal/{t=$2} /^MemAvailable/{a=$2} END{printf "%d / %d MB", (t-a)/1024, t/1024}' /proc/meminfo)"
            echo "disk=$(df -h / | awk 'NR==2{print $3 " / " $2 " (" $5 ")"}')"
            echo "tor=$(tor --version 2>/dev/null | head -n1 | sed 's/^Tor version //; s/\\.$//')"
            echo "user=$(id -un)"
        `]
        stdout: StdioCollector {
            onStreamFinished: {
                const o = {};
                for (const l of text.split("\n")) {
                    const i = l.indexOf("=");
                    if (i > 0) o[l.substring(0, i)] = l.substring(i + 1);
                }
                root.info = o;
            }
        }
    }
    Timer { interval: 15000; running: root.watchers > 0; repeat: true; triggeredOnStart: true; onTriggered: collect.running = true }
}
