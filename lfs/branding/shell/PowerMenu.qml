import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import Quickshell.Wayland

// Power menu: the power icon in the bar. Shut down / restart go through /run/privos/power.sock, a systemd socket
// that only the group "power" can reach (stage2/79-power.sh): there is no polkit in PrivOS.
// Keys: s = shut down, r = restart, o = log out, u = suspend (Standby, only where the computer can), Esc = cancel.
Scope {
    id: root

    function request(cmd) {
        Session.powerOpen = false;
        sock.pending = cmd;
        sock.connected = true;
    }

    // Shut down, restart and log out: the screen fades to black while the goodbye sound plays, then it happens. (Sleep is at once.)
    property string leaving: ""
    readonly property bool soundOn: Prefs.get("sounds", true) && Prefs.get("soundsVolume", 70) > 0
    function finish() {
        const a = root.leaving;
        root.leaving = "";
        if (a === "logout") {
            Session.powerOpen = false;
            Hyprland.dispatch("hl.dsp.exit()");
        } else if (a !== "") {
            request(a);
        }
    }
    Timer { id: goodbye; onTriggered: root.finish() }

    function act(action) {
        if (root.leaving !== "") return;                    // already on its way
        if (action === "suspend") { request(action); return; }
        root.leaving = action;
        if (soundOn) Quickshell.execDetached(["privos-audio", "play", "desktop-logout"]);
        goodbye.interval = soundOn ? 2000 : Math.max(1, Theme.dur(450));      // the goodbye melody needs about 1.7 s (+ 0.35 s when the sound card is asleep)
        goodbye.restart();
    }

    IpcHandler {
        target: "power"
        function toggle(): void { Session.powerOpen = !Session.powerOpen; }       // `privos-shell power` (also for tests)
    }

    Connections {
        target: Session
        // the lid, the idle timer and Settings ask for sleep this way; the goodbye applies to the power menu only
        function onPowerRequested(action) { if (action === "suspend" || action.indexOf("lid ") === 0) root.request(action); else root.act(action); }
    }

    Socket {
        id: sock
        path: "/run/privos/power.sock"
        property string pending: ""
        onConnectedChanged: {
            if (connected && pending !== "") {
                write(pending + "\n");
                flush();
                pending = "";
            }
        }
        onError: err => console.warn("power socket: " + err)
    }

    LazyLoader {
        active: Session.powerOpen

        PanelWindow {
            screen: Screens.focusedScreen
            anchors { top: true; bottom: true; left: true; right: true }
            exclusionMode: ExclusionMode.Ignore
            color: "transparent"
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "privos-power"
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive

            property bool up: false
            Component.onCompleted: up = true

            // the dark backdrop: fades in, and to full black when the computer is going down
            Rectangle {
                anchors.fill: parent
                color: "black"
                opacity: root.leaving !== "" ? 1 : up ? 0.6 : 0
                Behavior on opacity { Anim { ms: root.leaving !== "" ? 900 : 160 } }
            }

            MouseArea { anchors.fill: parent; onClicked: if (root.leaving === "") Session.powerOpen = false }

            Item {
                anchors.fill: parent
                focus: true
                Component.onCompleted: forceActiveFocus()
                Keys.onEscapePressed: if (root.leaving === "") Session.powerOpen = false
                Keys.onPressed: event => {
                    if (event.key === Qt.Key_S) root.act("poweroff");
                    else if (event.key === Qt.Key_R) root.act("reboot");
                    else if (event.key === Qt.Key_O) root.act("logout");
                    else if (event.key === Qt.Key_U && Sys.canSuspend) root.act("suspend");
                }
            }

            T {
                visible: Role.priv
                opacity: root.leaving === "" && up ? 1 : 0
                Behavior on opacity { Anim { ms: 200 } }
                anchors { horizontalCenter: parent.horizontalCenter; top: buttons.bottom; topMargin: 24 }
                text: Theme.iconGhost + "  " + I18n.tr("Private session: logging out or shutting down erases everything in it.")
                color: Theme.pink
            }

            RowLayout {
                id: buttons
                anchors.centerIn: parent
                spacing: 18
                opacity: root.leaving === "" && up ? 1 : 0
                transform: Translate { y: root.leaving === "" && up ? 0 : 14; Behavior on y { Anim { ms: 260 } } }
                Behavior on opacity { Anim { ms: root.leaving === "" ? 220 : 260 } }

                Repeater {
                    model: {
                        const items = [{ icon: Theme.iconLogout, label: I18n.tr("Log out"), action: "logout", hint: "O", tint: Theme.soft }];
                        if (Sys.canSuspend) items.push({ icon: Theme.iconSleep, label: I18n.tr("Suspend"), action: "suspend", hint: "U", tint: Theme.soft });
                        items.push({ icon: Theme.iconRestart, label: I18n.tr("Restart"), action: "reboot", hint: "R", tint: Theme.soft });
                        items.push({ icon: Theme.iconPower, label: I18n.tr("Shut down"), action: "poweroff", hint: "S", tint: Theme.red });
                        return items;
                    }

                    Rectangle {
                        id: btn
                        required property var modelData
                        implicitWidth: 132
                        implicitHeight: 132
                        radius: Theme.radius
                        color: area.containsMouse ? Theme.line : Theme.bg
                        border.width: 1
                        border.color: area.containsMouse ? modelData.tint : Theme.edge
                        scale: area.containsMouse ? 1.04 : 1
                        Behavior on scale { Anim { ms: 140 } }
                        Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
                        Behavior on border.color { ColorAnimation { duration: Theme.dur(120) } }

                        ColumnLayout {
                            anchors.centerIn: parent
                            spacing: 8
                            T { Layout.alignment: Qt.AlignHCenter; text: btn.modelData.icon; color: btn.modelData.tint; font.pixelSize: 38 }
                            T { Layout.alignment: Qt.AlignHCenter; text: btn.modelData.label }
                            T { Layout.alignment: Qt.AlignHCenter; text: btn.modelData.hint; color: Theme.dim; font.pixelSize: 11 }
                        }

                        MouseArea {
                            id: area
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.act(btn.modelData.action)
                        }
                    }
                }
            }
        }
    }
}
