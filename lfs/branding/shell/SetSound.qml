import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

// Sound: the volume and the devices of the speakers and of the microphone, a level meter to try the microphone, and the system
// sounds (the sounds for a USB stick, a notification, the charger, ...). Everything goes through privos-volume (WirePlumber) and
// privos-audio; the settings of the system sounds are in settings.json (sounds, soundsVolume, soundsStartup).
ColumnLayout {
    id: page
    spacing: 14

    property var sinks: []                  // the output devices: [{ id, def, name }]
    property var sources: []                // the input devices
    property bool listening: false          // the level meter runs: only when asked, because it uses the microphone
    property real level: 0                  // 0..100, the louder channel
    property int volumeAsked: -1            // the volume the slider wants; sent a moment later (not on every pixel)
    property int micAsked: -1

    function parseDevices(text) {
        const out = [];
        for (const l of text.split("\n")) {
            const p = l.split("\t");
            if (p.length >= 3 && /^\d+$/.test(p[0])) out.push({ id: parseInt(p[0]), def: p[1] === "1", name: p.slice(2).join("\t") });
        }
        return out;
    }
    function defaultOf(list) {
        for (const d of list) if (d.def) return d.id;
        return list.length > 0 ? list[0].id : -1;
    }
    function options(list) { return list.map(d => ({ value: d.id, label: d.name })); }
    function reload() { Audio.refresh(); listSinks.running = true; listSources.running = true; }
    function play(name) { Quickshell.execDetached(["privos-audio", "play", "-f", name]); }

    Process {
        id: listSinks
        command: ["privos-volume", "devices", "sink"]
        stdout: StdioCollector { onStreamFinished: page.sinks = page.parseDevices(text) }
    }
    Process {
        id: listSources
        command: ["privos-volume", "devices", "source"]
        stdout: StdioCollector { onStreamFinished: page.sources = page.parseDevices(text) }
    }
    Component.onCompleted: reload()
    Component.onDestruction: meter.running = false

    // while a slider is dragged the sound follows, but not more often than every 100 ms
    Timer {
        id: sendVolume
        interval: 100
        onTriggered: {
            if (page.volumeAsked >= 0) Quickshell.execDetached(["privos-volume", "set", String(page.volumeAsked)]);
            if (page.micAsked >= 0) Quickshell.execDetached(["privos-volume", "set-mic", String(page.micAsked)]);
            page.volumeAsked = -1;
            page.micAsked = -1;
        }
    }

    // the microphone level meter: privos-play --level prints "LEFT RIGHT" in percent ten times a second
    Process {
        id: meter
        running: page.listening
        command: ["privos-play", "--level"]
        stdout: SplitParser {
            onRead: line => {
                const w = line.trim().split(" ");
                if (w.length >= 1 && /^\d+$/.test(w[0])) page.level = Math.max(parseInt(w[0]), w.length > 1 && /^\d+$/.test(w[1]) ? parseInt(w[1]) : 0);
            }
        }
        onExited: { page.listening = false; page.level = 0; }
    }
    Timer { interval: 30000; running: page.listening; onTriggered: page.listening = false }       // the microphone is never left open by accident

    SetCard {
        title: I18n.tr("No sound")
        visible: !Audio.available && !Audio.micAvailable
        T {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.sub
            text: I18n.tr("No sound device found, or the sound server is not running yet. A USB headset or speaker is found as soon as it is plugged in.")
        }
        SetRow {
            title: I18n.tr("Look again")
            GwButton { label: I18n.tr("Search"); tint: Theme.accent; onClicked: page.reload() }
        }
    }

    // ------------------------------------------------------------------ speakers
    SetCard {
        title: I18n.tr("Output")
        visible: Audio.available
        SetRow {
            title: I18n.tr("Volume")
            hint: I18n.tr("The volume keys of the keyboard do the same.")
            SetSlider {
                from: 0
                to: 100
                value: Audio.volume
                unit: " %"
                onMoved: v => { page.volumeAsked = Math.round(v); if (!sendVolume.running) sendVolume.start(); }
                onReleased: v => { Audio.setVolume(Math.round(v)); page.volumeAsked = -1; sendVolume.stop(); }
            }
        }
        SetRow {
            title: I18n.tr("Mute")
            SetSwitch { checked: Audio.muted; onToggled: Audio.toggleMute() }
        }
        SetRow {
            visible: page.sinks.length > 1
            title: I18n.tr("Output device")
            hint: I18n.tr("Speakers, headphones, HDMI or a USB device.")
            SetDropdown {
                options: page.options(page.sinks)
                current: page.defaultOf(page.sinks)
                onPicked: value => { Quickshell.execDetached(["privos-volume", "default", String(value)]); reloadLater.restart(); }
            }
        }
        SetRow {
            title: I18n.tr("Play a test sound")
            GwButton { label: I18n.tr("Test"); tint: Theme.accent; onClicked: page.play("message-new-instant") }
        }
    }

    // ------------------------------------------------------------------ microphone
    SetCard {
        title: I18n.tr("Microphone")
        visible: Audio.micAvailable
        SetRow {
            title: I18n.tr("Volume")
            SetSlider {
                from: 0
                to: 100
                value: Audio.micVolume
                unit: " %"
                onMoved: v => { page.micAsked = Math.round(v); if (!sendVolume.running) sendVolume.start(); }
                onReleased: v => { Audio.setMicVolume(Math.round(v)); page.micAsked = -1; sendVolume.stop(); }
            }
        }
        SetRow {
            title: I18n.tr("Mute")
            hint: I18n.tr("The microphone key of the laptop does the same. A red microphone in the bar shows when a program is recording.")
            SetSwitch { checked: Audio.micMuted; onToggled: Audio.toggleMicMute() }
        }
        SetRow {
            visible: page.sources.length > 1
            title: I18n.tr("Input device")
            hint: I18n.tr("The microphone of the laptop, a headset or a USB microphone.")
            SetDropdown {
                options: page.options(page.sources)
                current: page.defaultOf(page.sources)
                onPicked: value => { Quickshell.execDetached(["privos-volume", "default", String(value)]); reloadLater.restart(); }
            }
        }
        SetRow {
            title: I18n.tr("Try the microphone")
            hint: I18n.tr("Shows how loud it hears you. It listens only while this is on (at most 30 seconds); nothing is recorded.")
            Rectangle {
                Layout.preferredWidth: 150
                implicitHeight: 8
                radius: Theme.radius
                color: Theme.line
                Rectangle {
                    width: parent.width * Math.min(100, page.level) / 100
                    height: parent.height
                    radius: Theme.radius
                    color: page.level > 90 ? Theme.red : page.level > 70 ? Theme.amber : Theme.green
                    Behavior on width { Anim { ms: 80 } }
                }
            }
            GwButton {
                label: page.listening ? I18n.tr("Stop") : I18n.tr("Listen")
                tint: page.listening ? Theme.red : Theme.accent
                onClicked: page.listening = !page.listening
            }
        }
    }

    // ------------------------------------------------------------------ system sounds
    SetCard {
        title: I18n.tr("System sounds")
        hint: I18n.tr("A sound for the start-up, a notification, a USB stick or card going in or out, the charger, a low battery, a screenshot and more.")
        SetRow {
            title: I18n.tr("Play system sounds")
            SetSwitch { checked: Prefs.get("sounds", true); onToggled: value => Prefs.set("sounds", value) }
        }
        SetRow {
            title: I18n.tr("Volume of the system sounds")
            SetSlider {
                from: 0
                to: 100
                value: Prefs.get("soundsVolume", 70)
                unit: " %"
                onReleased: v => Prefs.set("soundsVolume", Math.round(v))
            }
        }
        SetRow {
            title: I18n.tr("Start-up sound")
            hint: I18n.tr("A short melody when the desktop is ready.")
            SetSwitch { checked: Prefs.get("soundsStartup", true); onToggled: value => Prefs.set("soundsStartup", value) }
        }
        SetRow {
            title: I18n.tr("Listen to them")
            Flow {
                Layout.preferredWidth: 440
                spacing: 8
                Repeater {
                    model: [
                        { name: "system-boot",          label: I18n.tr("Start-up") },
                        { name: "message-new-instant",  label: I18n.tr("Notification") },
                        { name: "device-added",         label: I18n.tr("Plugged in") },
                        { name: "device-removed",       label: I18n.tr("Unplugged") },
                        { name: "power-plug",           label: I18n.tr("Charger") },
                        { name: "battery-low",          label: I18n.tr("Battery low") },
                        { name: "dialog-error",         label: I18n.tr("Error") },
                        { name: "screen-capture",       label: I18n.tr("Screenshot") }
                    ]
                    GwButton {
                        required property var modelData
                        label: modelData.label
                        tint: Theme.accent
                        onClicked: page.play(modelData.name)
                    }
                }
            }
        }
        T {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.dim
            font.pixelSize: 11
            text: I18n.tr("Your own sounds: put a WAV file with the same name into ~/.local/share/sounds/privos/stereo/ (for example device-added.wav).")
        }
    }

    Timer { id: reloadLater; interval: 600; onTriggered: page.reload() }
}
