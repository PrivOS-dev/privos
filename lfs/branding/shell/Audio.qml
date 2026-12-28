pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// The sound of the computer as the shell shows it: volume of the speakers and of the microphone, and whether a program is
// recording right now. It asks privos-volume (WirePlumber) every few seconds and is told at once by the volume keys (Osd.qml).
Singleton {
    id: root

    property bool available: false          // a sound server runs and there is an output device
    property int volume: 0
    property bool muted: false
    property bool micAvailable: false
    property int micVolume: 0
    property bool micMuted: false
    property bool micInUse: false           // a program records right now: some capture stream of a sound card is running

    readonly property string icon: muted || volume === 0 ? Theme.iconVolumeOff : volume < 34 ? Theme.iconVolumeLow
        : volume < 67 ? Theme.iconVolumeMedium : Theme.iconVolumeHigh

    function refresh() { poll.running = true; }

    // what the keys just did ("volume", "mic"; the brightness bar has nothing to remember here)
    function told(kind, percent, isMuted) {
        if (kind === "volume") { available = true; volume = percent; muted = isMuted; }
        else if (kind === "mic") { micAvailable = true; micVolume = percent; micMuted = isMuted; }
    }

    // the controls (the keys do the same through the same program)
    function setVolume(percent) { volume = percent; muted = false; Quickshell.execDetached(["privos-volume", "set", String(percent)]); }
    function setMicVolume(percent) { micVolume = percent; Quickshell.execDetached(["privos-volume", "set-mic", String(percent)]); }
    function stepVolume(up) { Quickshell.execDetached(["privos-volume", up ? "up" : "down"]); }
    function toggleMute() { Quickshell.execDetached(["privos-volume", "mute"]); }
    function toggleMicMute() { Quickshell.execDetached(["privos-volume", "mic-mute"]); }

    function parseState(line) {
        const m = /^(\d+) (on|muted)$/.exec((line ?? "").trim());
        return m ? { percent: parseInt(m[1]), muted: m[2] === "muted" } : null;
    }

    Process {
        id: poll
        command: ["sh", "-c", "privos-volume get 2>/dev/null || echo none; privos-volume mic 2>/dev/null || echo none; "
                  + "grep -qs 'state: RUNNING' /proc/asound/card*/pcm*c/sub*/status && echo yes || echo no"]
        stdout: StdioCollector {
            onStreamFinished: {
                const l = text.split("\n");
                const sp = root.parseState(l[0]);
                const mic = root.parseState(l[1]);
                root.available = sp !== null;
                if (sp) { root.volume = sp.percent; root.muted = sp.muted; }
                root.micAvailable = mic !== null;
                if (mic) { root.micVolume = mic.percent; root.micMuted = mic.muted; }
                root.micInUse = (l[2] ?? "").trim() === "yes";
            }
        }
    }
    Timer {
        interval: 4000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }
}
