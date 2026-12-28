import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

// Power: the battery, the brightness of the screen and of the keyboard light, sleep (suspend) and what closing the lid does.
// The brightness is changed by privos-brightness (through systemd-logind: a normal user may do that for his own session), sleep and the
// lid setting go to the power socket like the power menu does (PowerMenu.qml listens to Session.powerRequested).
ColumnLayout {
    id: page
    spacing: 14

    property int brightness: -1               // percent; -1: this computer has no backlight that can be changed (desktop PC, external monitor)
    property int kbdLevel: 0                  // the keyboard light: level and highest level (max 0: there is none)
    property int kbdMax: 0
    property bool hasLid: false
    property string lidAction: "suspend"

    Process {
        id: probe
        command: ["sh", "-c", `
            echo "screen=$(privos-brightness 2>/dev/null | head -n1 | tr -d '%')"
            echo "kbd=$(privos-brightness kbd 2>/dev/null | head -n1 | sed 's/^[^ ]* //')"
            echo "lid=$(grep -q 'Lid Switch' /proc/bus/input/devices 2>/dev/null && echo yes || echo no)"
            echo "action=$(sed -n 's/^HandleLidSwitch=//p' /etc/systemd/logind.conf.d/20-privos-lid.conf 2>/dev/null | head -n1)"
        `]
        stdout: StdioCollector {
            onStreamFinished: {
                const o = {};
                for (const l of text.split("\n")) {
                    const i = l.indexOf("=");
                    if (i > 0) o[l.substring(0, i)] = l.substring(i + 1).trim();
                }
                page.brightness = /^\d+$/.test(o.screen ?? "") ? parseInt(o.screen) : -1;
                const k = /^(\d+)\/(\d+)$/.exec(o.kbd ?? "");
                page.kbdLevel = k ? parseInt(k[1]) : 0;
                page.kbdMax = k ? parseInt(k[2]) : 0;
                page.hasLid = o.lid === "yes";
                page.lidAction = o.action === "ignore" ? "ignore" : "suspend";
            }
        }
    }
    Component.onCompleted: probe.running = true

    // while the slider is dragged the screen follows, but not more often than every 120 ms
    Timer {
        id: apply
        interval: 120
        onTriggered: Quickshell.execDetached(["privos-brightness", "set", String(page.brightness)])
    }

    function batteryText() {
        const p = Sys.batteryPercent + " %";
        if (Sys.batteryState === "charging") return p + ", " + I18n.tr("charging");
        if (Sys.batteryState === "full") return p + ", " + I18n.tr("fully charged");
        if (Sys.batteryState === "discharging") return p + ", " + I18n.tr("on battery");
        return p;
    }

    SetCard {
        title: I18n.tr("Battery")
        visible: Sys.hasBattery
        RowLayout {
            Layout.fillWidth: true
            spacing: 14
            T {
                text: Sys.batteryIcon
                font.pixelSize: 30
                color: Sys.batteryLow ? Theme.red : Sys.batteryState === "charging" ? Theme.green : Theme.soft
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6
                T { text: page.batteryText(); color: Sys.batteryLow ? Theme.red : Theme.text }
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 6
                    radius: Theme.radius
                    color: Theme.line
                    Rectangle {
                        width: parent.width * Math.max(0, Math.min(100, Sys.batteryPercent)) / 100
                        height: parent.height
                        radius: Theme.radius
                        color: Sys.batteryLow ? Theme.red : Sys.batteryState === "charging" ? Theme.green : Theme.accent
                    }
                }
            }
        }
    }

    SetCard {
        title: I18n.tr("Brightness")
        visible: page.brightness >= 0 || page.kbdMax > 0
        SetRow {
            visible: page.brightness >= 0
            title: I18n.tr("Screen")
            hint: I18n.tr("The brightness keys of the laptop do the same.")
            SetSlider {
                from: 3
                to: 100
                value: page.brightness
                unit: " %"
                onMoved: v => { page.brightness = Math.round(v); apply.restart(); }
                onReleased: v => { page.brightness = Math.round(v); apply.stop(); Quickshell.execDetached(["privos-brightness", "set", String(page.brightness)]); }
            }
        }
        SetRow {
            visible: page.kbdMax > 0
            title: I18n.tr("Keyboard light")
            SetChoice {
                options: {
                    const o = [{ value: 0, label: I18n.tr("Off") }];
                    for (let i = 1; i <= page.kbdMax; ++i) o.push({ value: i, label: page.kbdMax === 1 ? I18n.tr("On") : String(i) });
                    return o;
                }
                current: page.kbdLevel
                onPicked: value => { page.kbdLevel = value; Quickshell.execDetached(["privos-brightness", "kbd", String(value)]); }
            }
        }
    }

    SetCard {
        title: I18n.tr("Sleep")
        visible: Sys.canSuspend
        SetRow {
            title: I18n.tr("Suspend when idle")
            hint: I18n.tr("After this long without a key or a mouse movement. The screen is locked first. A video that is playing keeps the computer awake.")
            SetDropdown {
                options: [{ value: 0, label: I18n.tr("Never") }, { value: 5, label: "5 " + I18n.tr("minutes") }, { value: 10, label: "10 " + I18n.tr("minutes") },
                          { value: 15, label: "15 " + I18n.tr("minutes") }, { value: 30, label: "30 " + I18n.tr("minutes") },
                          { value: 60, label: "60 " + I18n.tr("minutes") }]
                current: Prefs.get("autosuspend", 0)
                onPicked: value => Prefs.set("autosuspend", value)
            }
        }
        SetRow {
            visible: page.hasLid
            title: I18n.tr("Closing the lid")
            hint: I18n.tr("With a screen or a dock connected, closing the lid never suspends.")
            SetChoice {
                options: [{ value: "suspend", label: I18n.tr("Suspend") }, { value: "ignore", label: I18n.tr("Do nothing") }]
                current: page.lidAction
                onPicked: value => { page.lidAction = value; Session.powerRequested("lid " + value); }
            }
        }
        SetRow {
            title: I18n.tr("Suspend now")
            hint: I18n.tr("The computer sleeps with the screen locked; a key or the power button wakes it.")
            GwButton {
                label: I18n.tr("Suspend")
                tint: Theme.accent
                onClicked: { Session.settingsOpen = false; Session.powerRequested("suspend"); }
            }
        }
    }

    SetCard {
        title: I18n.tr("Power")
        visible: !Sys.hasBattery && page.brightness < 0 && page.kbdMax === 0 && !Sys.canSuspend
        T {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.sub
            text: I18n.tr("Nothing to set here: this computer has no battery, no screen brightness to change and cannot suspend.")
        }
    }
}
