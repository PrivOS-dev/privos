import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

// On-screen display of the volume, microphone and brightness keys: a small pill at the bottom of the screen that fades in, stays
// a moment and fades out. The keys (privos-volume, privos-brightness --osd) write "KIND PERCENT MUTED" into
// $XDG_RUNTIME_DIR/privos-osd and the shell watches that file, so a key held down costs a file write and nothing else.
// `privos-shell osd KIND PERCENT MUTED` does the same by IPC (for scripts and tests).
Scope {
    id: root

    property string kind: "volume"          // volume, mic or brightness
    property int percent: 0
    property bool muted: false
    property bool live: false               // the window exists (while it is shown and while it fades out)
    property bool shown: false              // the pill is visible
    property bool armed: false              // the file is only believed after the shell has started (an old content is not shown again)

    function show(newKind, newPercent, newMuted) {
        if (newKind !== "volume" && newKind !== "mic" && newKind !== "brightness") return;
        kind = newKind;
        percent = Math.max(0, Math.min(100, Math.round(newPercent)));
        muted = newMuted;
        Audio.told(newKind, percent, newMuted);
        live = true;
        shown = true;
        hide.restart();
    }

    IpcHandler {
        target: "osd"
        function show(kind: string, percent: int, muted: bool): void { root.show(kind, percent, muted); }
    }

    FileView {
        path: (Quickshell.env("XDG_RUNTIME_DIR") ?? "/tmp") + "/privos-osd"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: {
            const w = text().trim().split(" ");
            if (!root.armed || w.length !== 3 || !/^\d+$/.test(w[1])) return;
            root.show(w[0], parseInt(w[1]), w[2] === "true");
        }
    }
    Timer { interval: 1500; running: true; onTriggered: root.armed = true }

    Timer { id: hide; interval: 1600; onTriggered: { root.shown = false; gone.restart(); } }
    Timer { id: gone; interval: Theme.dur(260) + 60; onTriggered: if (!root.shown) root.live = false }

    LazyLoader {
        active: root.live

        PanelWindow {
            id: win
            property bool up: false         // false while the window is new: the pill then fades in from below

            screen: Screens.focusedScreen
            anchors { bottom: true }
            margins { bottom: 76 }
            exclusionMode: ExclusionMode.Ignore
            implicitWidth: 300
            implicitHeight: 64
            color: "transparent"
            mask: Region {}                 // no input: clicks go to the window below
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "privos-osd"
            Component.onCompleted: up = true

            Rectangle {
                id: pill
                readonly property bool off: root.muted && root.kind !== "brightness"
                width: 280
                height: 52
                x: 10
                y: win.up && root.shown ? 6 : 18
                opacity: win.up && root.shown ? 1 : 0
                radius: Theme.radius
                color: Theme.panel
                border.width: 1
                border.color: Theme.edge
                Behavior on y { Anim { ms: 220 } }
                Behavior on opacity { Anim { ms: 180 } }

                RowLayout {
                    anchors { fill: parent; leftMargin: 20; rightMargin: 20 }
                    spacing: 14
                    T {
                        text: root.kind === "brightness" ? Theme.iconBrightness
                            : root.kind === "mic" ? (pill.off ? Theme.iconMicOff : Theme.iconMic)
                            : (pill.off || root.percent === 0 ? Theme.iconVolumeOff : root.percent < 34 ? Theme.iconVolumeLow
                               : root.percent < 67 ? Theme.iconVolumeMedium : Theme.iconVolumeHigh)
                        color: pill.off ? Theme.red : Theme.soft
                        font.pixelSize: 22
                        Layout.preferredWidth: 28
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 6
                        radius: Theme.radius
                        color: Theme.line
                        Rectangle {
                            width: parent.width * (pill.off ? 0 : root.percent) / 100
                            height: parent.height
                            radius: Theme.radius
                            color: Theme.accent
                            Behavior on width { Anim { ms: 120 } }
                        }
                    }
                    T {
                        text: pill.off ? I18n.tr("muted") : root.percent + "%"
                        color: pill.off ? Theme.red : Theme.sub
                        horizontalAlignment: Text.AlignRight
                        Layout.preferredWidth: 46
                    }
                }
            }
        }
    }
}
