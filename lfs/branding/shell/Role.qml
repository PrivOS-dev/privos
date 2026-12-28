pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// Which kind of session this is (chosen on the start screen):
//   private  the guest account: its home lives in RAM and is erased when the session ends (no lock screen: no password)
//   gateway  the Gateway desktop: the one with the Tor control centre
//   desktop  the normal Desktop: everything goes through Tor, except the apps that may use the VPN
// The guest is recognised by its name; the Gateway by /run/privos/role (written by the start screen).
Singleton {
    id: root

    readonly property bool priv: (Quickshell.env("USER") ?? "") === "guest"
    property string role: ""
    readonly property bool gateway: !priv && role === "gateway"
    readonly property string kind: priv ? "private" : gateway ? "gateway" : "desktop"

    // how much RAM the Private session's home holds right now (bytes; 0 outside a Private session)
    property real homeUsed: 0

    FileView {
        path: "/run/privos/role"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: root.role = text().trim()
        onLoadFailed: root.role = ""
    }

    Process {
        id: df
        command: ["df", "-B1", "--output=used", "/home/guest"]
        stdout: StdioCollector {
            onStreamFinished: {
                const n = parseInt(text.trim().split("\n").pop());
                root.homeUsed = isNaN(n) ? 0 : n;
            }
        }
    }
    Timer {
        interval: 5000
        repeat: true
        running: root.priv
        triggeredOnStart: true
        onTriggered: df.running = true
    }
}
