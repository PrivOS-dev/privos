import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland
import Quickshell.Widgets
import Quickshell.Services.SystemTray

// Top bar: one flat strip over the whole width (logo, workspaces | window title | status, clock)
PanelWindow {
    id: bar

    anchors { top: true; left: true; right: true }
    implicitHeight: Theme.bar
    exclusiveZone: implicitHeight
    color: Theme.bg
    WlrLayershell.namespace: "privos-bar"

    // --- the machine's status (Tor, RAM) comes from Sys.qml: one poll for all bars (not called Status: the system tray module has a type of that name)

    SystemClock {
        id: clock
        precision: SystemClock.Minutes
    }

    readonly property string lang: (Quickshell.env("LANG") ?? "en").substring(0, 2).toUpperCase()

    // --- this bar's screen: its own active workspace (every screen has one)
    readonly property var mon: Hyprland.monitorFor(bar.screen)

    // the small text of the bar
    component B: T { font.pixelSize: Theme.barFont }

    // a framed word: the kind of session this is, when it is not the plain Desktop
    component Tag: Rectangle {
        property alias text: word.text
        property color tone: Theme.sub
        implicitWidth: word.implicitWidth + 12
        implicitHeight: Theme.bar - 6
        radius: Theme.radius
        color: "transparent"
        border { width: 1; color: tone }
        T {
            id: word
            anchors.centerIn: parent
            font { pixelSize: Theme.barFont - 1; weight: Font.DemiBold; letterSpacing: 1.2 }
            color: parent.tone
        }
    }

    // --- left: logo, workspaces, kind of session
    RowLayout {
        id: left
        anchors { left: parent.left; leftMargin: 10; top: parent.top; bottom: parent.bottom }
        spacing: 10

        IconImage {
            implicitSize: Theme.bar - 7
            source: "file:///usr/share/icons/hicolor/22x22/apps/privos.png"
            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: Session.launcherOpen = !Session.launcherOpen
            }
        }

        RowLayout {
            spacing: 0
            Repeater {
                model: 5
                Item {
                    id: dot
                    required property int index
                    readonly property int ws: index + 1
                    readonly property bool active: (bar.mon ? bar.mon.activeWorkspace?.id : Hyprland.focusedWorkspace?.id) === ws
                    readonly property bool used: Hyprland.workspaces.values.some(w => w.id === ws)
                    implicitWidth: Theme.barFont + 6
                    implicitHeight: Theme.bar
                    B {
                        anchors.centerIn: parent
                        text: dot.ws
                        font.weight: dot.active ? Font.Bold : Font.Normal
                        color: dot.active ? Theme.accent : dot.used ? Theme.sub : Qt.darker(Theme.dim, 1.6)
                        Behavior on color { ColorAnimation { duration: Theme.dur(160) } }
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: Hyprland.dispatch('hl.dsp.focus({ workspace = "' + dot.ws + '" })')
                    }
                }
            }
        }

        // the Gateway desktop (teal when Tor is connected, amber while it is not)
        Tag { visible: Role.gateway; tone: Gateway.online ? Theme.teal : Theme.amber; text: I18n.tr("gateway").toUpperCase() }
        // the Private session: how much of the RAM its home holds (everything in it is erased when the session ends)
        Tag { visible: Role.priv; tone: Theme.pink; text: (I18n.tr("private") + " " + Math.round(Role.homeUsed / 1048576) + " MB").toUpperCase() }
    }

    // --- center: the title of the active window, on the screen where that window is (PrivOS' own windows are found by their English titles
    // everywhere; here they get their name in the language of the desktop)
    readonly property var ownTitles: ({ "PrivOS Settings": I18n.tr("Settings"), "PrivOS Apps": I18n.tr("Apps"), "PrivOS Files": I18n.tr("Files"),
                                             "PrivOS Phone": I18n.tr("Photos from the phone"), "PrivOS Send": I18n.tr("Send over Tor"), "PrivOS Screenshot": I18n.tr("Screenshot") })
    readonly property string title: !bar.mon || Hyprland.activeToplevel?.monitor?.name === bar.mon.name ? (Hyprland.activeToplevel?.title ?? "") : ""
    B {
        anchors { horizontalCenter: parent.horizontalCenter; verticalCenter: parent.verticalCenter }
        visible: text !== "" && Prefs.get("showTitle", true)
        text: bar.ownTitles[bar.title] ?? bar.title
        elide: Text.ElideRight
        horizontalAlignment: Text.AlignHCenter
        color: Theme.sub
        width: Math.min(implicitWidth, Math.max(0, bar.width - 2 * Math.max(left.width, right.width) - 60))
    }

    // --- right: tray, what runs outside Tor, network/Tor, memory, sound, battery, language, lock, clock, power
    RowLayout {
        id: right
        anchors { right: parent.right; rightMargin: 10; top: parent.top; bottom: parent.bottom }
        spacing: 12

        Repeater {
            model: SystemTray.items
            IconImage {
                id: trayIcon
                required property SystemTrayItem modelData
                implicitSize: Theme.barFont + 3
                source: modelData.icon
                MouseArea {
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    cursorShape: Qt.PointingHandCursor
                    onClicked: mouse => {
                        const item = trayIcon.modelData;
                        if (mouse.button === Qt.LeftButton && !item.onlyMenu) item.activate();
                        else if (item.hasMenu) {
                            const p = trayIcon.mapToItem(null, 0, trayIcon.height + 10);
                            item.display(bar, p.x, p.y);
                        }
                    }
                }
            }
        }

        // what plays: click = the music card, middle click = pause
        Item {
            visible: Media.shown
            implicitWidth: musicRow.implicitWidth
            implicitHeight: musicRow.implicitHeight
            RowLayout {
                id: musicRow
                spacing: 6
                B { text: Media.playing ? Theme.iconMusic : Theme.iconPause; color: Media.playing ? Theme.soft : Theme.dim }
                B { text: Media.line; color: Media.playing ? Theme.sub : Theme.dim; elide: Text.ElideRight; Layout.maximumWidth: Theme.barFont * 20 }
            }
            MouseArea {
                anchors { fill: parent; margins: -4 }
                acceptedButtons: Qt.LeftButton | Qt.MiddleButton
                cursorShape: Qt.PointingHandCursor
                onClicked: mouse => { if (mouse.button === Qt.MiddleButton) Media.toggle(); else Session.musicOpen = !Session.musicOpen; }
            }
        }

        // apps that run behind the app lock: a click asks for the PIN and brings their windows back
        Repeater {
            model: ScriptModel { values: AppLock.hiding }
            Item {
                id: lockedApp
                required property string modelData
                implicitWidth: lockedRow.implicitWidth
                implicitHeight: lockedRow.implicitHeight
                RowLayout {
                    id: lockedRow
                    spacing: 5
                    IconImage { implicitSize: Theme.barFont + 3; source: AppLock.iconOf(lockedApp.modelData); opacity: 0.5 }
                    B { text: Theme.iconLock; color: Theme.dim }
                }
                MouseArea { anchors { fill: parent; margins: -4 } cursorShape: Qt.PointingHandCursor; onClicked: AppLock.ask(lockedApp.modelData, null) }
            }
        }

        // the vault is open and no window shows it (Super+P): a click locks it
        Item {
            visible: Vault.quiet
            implicitWidth: vaultSymbol.implicitWidth
            implicitHeight: vaultSymbol.implicitHeight
            B { id: vaultSymbol; text: FilesText.iconKey; color: Theme.green }
            MouseArea { anchors { fill: parent; margins: -4 } cursorShape: Qt.PointingHandCursor; onClicked: Vault.store.lockVault("") }
        }

        // a door to the outside is open: photos from the phone, or files for a friend over Tor (click: its window)
        Item {
            visible: Sharing.busy
            implicitWidth: shareSymbol.implicitWidth
            implicitHeight: shareSymbol.implicitHeight
            B { id: shareSymbol; text: Sharing.iconShare; color: Theme.amber }
            MouseArea { anchors { fill: parent; margins: -4 } cursorShape: Qt.PointingHandCursor; onClicked: Sharing.front() }
        }

        // Wi-Fi (only on a computer that has it, and in the normal session): click = Settings > Network and Tor
        Item {
            visible: Wifi.hardware && Wifi.access
            implicitWidth: wifiSymbol.implicitWidth
            implicitHeight: wifiSymbol.implicitHeight
            B { id: wifiSymbol; text: Wifi.icon; color: Wifi.online ? Theme.soft : Theme.dim }
            MouseArea {
                anchors { fill: parent; margins: -4 }
                cursorShape: Qt.PointingHandCursor
                onClicked: { Session.settingsPage = "network"; Session.settingsOpen = true; }
            }
        }

        RowLayout {
            spacing: 6
            B { text: Theme.iconShield; color: Sys.netColor }
            B { visible: Sys.vpn === "on"; text: "VPN +"; color: Sys.netColor }
            B { text: Sys.netText; color: Sys.netColor }
        }

        RowLayout {
            visible: Prefs.get("showRam", true)
            spacing: 6
            B { text: Theme.iconMemory; color: Theme.soft }
            B { text: Sys.memUsed + " MB"; color: Theme.sub }
        }

        // an app sees the screen right now (Casting.qml): a click shows what it sees, and ends it
        Item {
            visible: Casting.active
            implicitWidth: castRow.implicitWidth
            implicitHeight: castRow.implicitHeight
            RowLayout {
                id: castRow
                spacing: 6
                B { text: Theme.iconCast; color: Theme.red }
                B { text: Casting.who; color: Theme.red; elide: Text.ElideRight; Layout.maximumWidth: Theme.barFont * 16 }
            }
            MouseArea {
                anchors { fill: parent; margins: -4 }
                cursorShape: Qt.PointingHandCursor
                onClicked: Session.castOpen = !Session.castOpen
            }
        }

        // a program is recording with the microphone right now: red, so it is never a surprise (Settings > Sound)
        RowLayout {
            visible: Audio.micInUse
            spacing: 6
            B { text: Theme.iconMic; color: Theme.red }
        }

        // the speakers: click = Settings > Sound, the wheel = louder / quieter, middle click = mute
        Item {
            visible: Audio.available
            implicitWidth: volRow.implicitWidth
            implicitHeight: volRow.implicitHeight
            RowLayout {
                id: volRow
                spacing: 6
                B { text: Audio.icon; color: Audio.muted ? Theme.dim : Theme.soft }
                B { text: Audio.muted ? "–" : Audio.volume + "%"; color: Theme.sub }
            }
            MouseArea {
                anchors { fill: parent; margins: -4 }
                acceptedButtons: Qt.LeftButton | Qt.MiddleButton
                cursorShape: Qt.PointingHandCursor
                onClicked: mouse => {
                    if (mouse.button === Qt.MiddleButton) Audio.toggleMute();
                    else { Session.settingsPage = "sound"; Session.settingsOpen = true; }
                }
                onWheel: wheel => Audio.stepVolume(wheel.angleDelta.y > 0)
            }
        }

        // the battery of a laptop (nothing on a desktop PC): red when nearly empty, green while it charges
        RowLayout {
            visible: Sys.hasBattery
            spacing: 6
            readonly property color tone: Sys.batteryLow ? Theme.red : Sys.batteryState === "charging" ? Theme.green
                : Sys.batteryState === "discharging" && Sys.batteryPercent <= 30 ? Theme.amber : Theme.soft
            B { text: Sys.batteryIcon; color: parent.tone }
            B { text: Sys.batteryPercent + "%"; color: Sys.batteryLow ? Theme.red : Theme.sub }
        }

        B { text: bar.lang; color: Theme.dim }

        B {
            visible: !Role.priv
            text: Theme.iconLock
            color: Theme.sub
            MouseArea {
                anchors.fill: parent
                anchors.margins: -4
                cursorShape: Qt.PointingHandCursor
                onClicked: Session.locked = true
            }
        }

        RowLayout {
            spacing: 6
            B { text: Qt.locale().toString(clock.date, Prefs.get("clock24", true) ? "HH:mm" : "h:mm AP"); font.weight: Font.DemiBold; color: Theme.accent }
            B { visible: Prefs.get("showDate", true); text: Qt.locale().toString(clock.date, "ddd d MMM").toLowerCase(); color: Theme.dim }
        }

        B {
            text: Theme.iconPower
            color: Theme.sub
            MouseArea {
                anchors.fill: parent
                anchors.margins: -4
                cursorShape: Qt.PointingHandCursor
                onClicked: Session.powerOpen = !Session.powerOpen
            }
        }
    }
}
