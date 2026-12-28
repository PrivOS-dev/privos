import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Services.Pam

// Lock screen: `privos-shell lock` (Super+L) or the lock button in the bar. Unlocks with the account password (PAM).
Scope {
    id: root

    property string buffer: ""
    property string status: ""
    property bool quietLock: false          // the next lock is silent (the lock before sleep: privos-sleep-lock.service)
    signal wrong()                          // a wrong password: the field shakes

    // the picture behind it: the one of the desktop (Settings > Appearance)
    readonly property string standard: "file:///usr/share/backgrounds/privos/" + (Role.gateway ? "gateway" : "default") + ".png"
    property string chosen: ""
    readonly property string picture: chosen.startsWith("/") ? "file://" + chosen.split("/").map(encodeURIComponent).join("/") : standard
    FileView {
        path: Prefs.dir + "/wallpaper"
        watchChanges: true
        printErrors: false                  // no picture chosen
        onFileChanged: reload()
        onLoaded: root.chosen = text().split("\n")[0].trim()
        onLoadFailed: root.chosen = ""
    }

    function sound(name) { Quickshell.execDetached(["privos-audio", "play", name]); }

    // the lock and unlock sounds
    Connections {
        target: Session
        function onLockedChanged() {
            if (Session.locked) {
                if (!root.quietLock) root.sound("screen-lock");
                root.quietLock = false;
            } else {
                root.sound("screen-unlock");
            }
        }
    }

    IpcHandler {
        target: "lock"
        function lock(): void { if (!Role.priv) Session.locked = true; }     // the guest has no password to unlock with
        function lockQuiet(): void { if (!Role.priv) { root.quietLock = true; Session.locked = true; } }
        function isLocked(): bool { return Session.locked; }                 // for scripts and tests: quickshell ipc call lock isLocked
    }

    WlSessionLock {
        locked: Session.locked

        WlSessionLockSurface {
            color: Theme.bg

            SystemClock { id: clock; precision: SystemClock.Seconds }

            Image {
                anchors.fill: parent
                // the picture of the desktop, much darker; black until it is there, and the default one if it cannot be shown
                source: root.picture
                asynchronous: true
                sourceSize.width: parent.width
                onStatusChanged: if (status === Image.Error && root.picture !== root.standard) source = root.standard
                fillMode: Image.PreserveAspectCrop
                opacity: 0.3
            }

            ColumnLayout {
                id: content
                anchors.centerIn: parent
                spacing: 16
                property bool up: false
                opacity: up ? 1 : 0
                transform: Translate { y: content.up ? 0 : 16; Behavior on y { Anim { ms: 420 } } }
                Behavior on opacity { Anim { ms: 380 } }
                Component.onCompleted: up = true

                T {
                    Layout.alignment: Qt.AlignHCenter
                    text: Qt.locale().toString(clock.date, Prefs.get("clock24", true) ? "HH:mm" : "h:mm AP")
                    font.pixelSize: 96
                    font.weight: Font.Light
                }
                T {
                    Layout.alignment: Qt.AlignHCenter
                    text: Qt.locale().toString(clock.date, "dddd, d MMMM")
                    color: Theme.sub
                    font.pixelSize: 18
                }

                Rectangle {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.topMargin: 24
                    implicitWidth: 320
                    implicitHeight: 44
                    radius: Theme.radius
                    color: Theme.panel
                    border.width: 1
                    border.color: pam.active ? Theme.soft : root.status !== "" ? Theme.red : Theme.edge
                    Behavior on border.color { ColorAnimation { duration: Theme.dur(160) } }
                    transform: Translate { id: shakeT }
                    Connections { target: root; function onWrong() { shake.restart(); } }
                    SequentialAnimation {
                        id: shake
                        NumberAnimation { target: shakeT; property: "x"; to: -14; duration: Theme.dur(50) }
                        NumberAnimation { target: shakeT; property: "x"; to: 12; duration: Theme.dur(70) }
                        NumberAnimation { target: shakeT; property: "x"; to: -8; duration: Theme.dur(60) }
                        NumberAnimation { target: shakeT; property: "x"; to: 5; duration: Theme.dur(50) }
                        NumberAnimation { target: shakeT; property: "x"; to: 0; duration: Theme.dur(50) }
                    }

                    TextInput {
                        id: input
                        anchors { fill: parent; leftMargin: 22; rightMargin: 22 }
                        verticalAlignment: TextInput.AlignVCenter
                        horizontalAlignment: TextInput.AlignHCenter
                        echoMode: TextInput.Password
                        passwordCharacter: "•"
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: 16
                        enabled: !pam.active
                        focus: true
                        clip: true
                        Component.onCompleted: forceActiveFocus()
                        // a disabled item loses the keyboard focus: take it back after the password check
                        onEnabledChanged: if (enabled) forceActiveFocus()
                        onAccepted: {
                            if (pam.active || text === "") return;
                            root.status = "";
                            root.buffer = text;
                            text = "";
                            pam.start();
                        }
                        Keys.onEscapePressed: text = ""
                    }
                    T {
                        visible: input.text === "" && !pam.active
                        anchors.centerIn: parent
                        text: I18n.tr("password")
                        color: Theme.dim
                    }
                }

                T {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredHeight: 18
                    text: pam.active ? I18n.tr("checking ...") : root.status
                    color: pam.active ? Theme.sub : Theme.red
                    font.pixelSize: 12
                }
            }
        }
    }

    PamContext {
        id: pam
        config: "privos-lock"
        configDirectory: Quickshell.shellPath("pam")

        onResponseRequiredChanged: {
            if (!responseRequired) return;
            respond(root.buffer);
            root.buffer = "";
        }
        onCompleted: result => {
            if (result === PamResult.Success) {
                root.status = "";
                Session.locked = false;
            } else if (result === PamResult.MaxTries) {
                root.status = I18n.tr("too many attempts, wait a moment");
            } else {
                root.status = I18n.tr("wrong password");
                root.wrong();
            }
        }
    }
}
