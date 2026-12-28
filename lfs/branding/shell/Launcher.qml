import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import Quickshell.Wayland
import Quickshell.Widgets

// Application launcher: press Super once (or Super+Space, or `privos-shell launcher`), or click the logo in the bar.
Scope {
    id: root

    IpcHandler {
        target: "launcher"
        function toggle(): void { Session.launcherOpen = !Session.launcherOpen; }
    }
    // Super on its own: Hyprland tells the shell directly when the key comes up again (hyprland.lua), without starting a program for it
    GlobalShortcut { appid: "privos"; name: "launcher"; description: "Application launcher"; onReleased: Session.launcherOpen = !Session.launcherOpen }

    // last pointer position (window coordinates): only a real mouse movement may select a row,
    // not rows that slide under a resting pointer (list opens, typing changes the list)
    property real mx: -1
    property real my: -1

    function launch(entry) {
        if (!entry) return;
        Session.launcherOpen = false;
        Start.entry(entry);
    }

    // the window stays while it fades out (Theme.dur(170) ms), then it is gone and costs nothing
    property bool alive: false
    Timer { id: fadeOut; interval: Theme.dur(170) + 60; onTriggered: root.alive = false }
    Connections {
        target: Session
        function onLauncherOpenChanged() {
            if (Session.launcherOpen) { root.alive = true; fadeOut.stop(); }
            else fadeOut.restart();
        }
    }

    LazyLoader {
        active: root.alive

        PanelWindow {
            id: win
            property bool up: false         // false while the window is new, so that it fades in; false again when it is closing
            readonly property bool shown: up && Session.launcherOpen

            screen: Screens.focusedScreen
            anchors { top: true; bottom: true; left: true; right: true }
            exclusionMode: ExclusionMode.Ignore
            color: "transparent"
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "privos-launcher"
            WlrLayershell.keyboardFocus: Session.launcherOpen ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None

            Component.onCompleted: { root.mx = -1; root.my = -1; up = true; }
            // opened again while it was still fading out: start with an empty search
            Connections {
                target: Session
                function onLauncherOpenChanged() { if (Session.launcherOpen) { input.text = ""; input.forceActiveFocus(); } }
            }

            // the dark backdrop (it also catches the click that closes the launcher)
            Rectangle {
                anchors.fill: parent
                color: "black"
                opacity: win.shown ? 0.6 : 0
                Behavior on opacity { Anim { ms: 170 } }
            }
            MouseArea { anchors.fill: parent; onClicked: Session.launcherOpen = false }

            Rectangle {
                anchors.centerIn: parent
                width: 520
                height: Math.min(440, 78 + list.contentHeight)
                radius: Theme.radius
                color: Theme.bg
                border.color: Theme.edge
                border.width: 1
                opacity: win.shown ? 1 : 0
                scale: win.shown ? 1 : 0.95
                Behavior on opacity { Anim { ms: 170 } }
                Behavior on scale { Anim { ms: 210 } }
                Behavior on height { Anim { ms: 150 } }

                MouseArea { anchors.fill: parent }   // clicks on the card do not close the launcher

                ColumnLayout {
                    anchors { fill: parent; margins: 14 }
                    spacing: 10

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 40
                        radius: Theme.radius
                        color: Theme.bgAlt

                        TextInput {
                            id: input
                            anchors { fill: parent; leftMargin: 18; rightMargin: 18 }
                            verticalAlignment: TextInput.AlignVCenter
                            color: Theme.text
                            font.family: Theme.font
                            font.pixelSize: 15
                            clip: true
                            focus: true
                            Component.onCompleted: forceActiveFocus()
                            onTextChanged: { list.picked = false; list.currentIndex = 0; }
                            Keys.onEscapePressed: Session.launcherOpen = false
                            Keys.onDownPressed: { list.picked = true; list.incrementCurrentIndex(); }
                            Keys.onUpPressed: { list.picked = true; list.decrementCurrentIndex(); }
                            onAccepted: root.launch(list.currentItem?.entry)
                        }
                        T {
                            visible: input.text === ""
                            anchors { left: parent.left; leftMargin: 18; verticalCenter: parent.verticalCenter }
                            text: I18n.tr("Search applications")
                            color: Theme.dim
                        }
                    }

                    ListView {
                        id: list
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 2
                        currentIndex: 0
                        // true once the user chose a row (arrow keys or real mouse movement); until then the first
                        // row stays selected even while entries are still being added to the list
                        property bool picked: false
                        onCountChanged: if (!picked) currentIndex = 0
                        onCurrentIndexChanged: positionViewAtIndex(currentIndex, ListView.Contain)
                        model: ScriptModel {
                            values: {
                                const q = input.text.toLowerCase();
                                // names that start with the query first, then names that contain it, then the description
                                const rank = a => {
                                    const n = a.name.toLowerCase();
                                    return n.startsWith(q) ? 0 : n.includes(q) ? 1 : 2;
                                };
                                return DesktopEntries.applications.values
                                    .filter(a => !a.noDisplay && (Sharing.possible || a.id !== "privos-phone") && (q === "" || a.name.toLowerCase().includes(q) || (a.genericName ?? "").toLowerCase().includes(q)
                                                                  || (q.length > 1 && a.keywords.some(k => k.toLowerCase().startsWith(q)))))
                                    .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
                            }
                        }
                        delegate: Rectangle {
                            id: row
                            required property var modelData
                            required property int index
                            readonly property var entry: modelData
                            width: ListView.view.width
                            height: 38
                            radius: Theme.radius
                            color: ListView.isCurrentItem ? Theme.line : "transparent"
                            Behavior on color { ColorAnimation { duration: Theme.dur(90) } }

                            RowLayout {
                                anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                                spacing: 10
                                IconImage {
                                    implicitSize: 22
                                    source: Quickshell.iconPath(row.modelData.icon, "application-x-executable")
                                }
                                T { text: row.modelData.name; Layout.fillWidth: true; elide: Text.ElideRight }
                                T { visible: AppLock.isLocked(row.modelData.id); text: Theme.iconLock; color: Theme.sub; font.pixelSize: 12 }
                                T { text: row.modelData.genericName ?? ""; color: Theme.dim; font.pixelSize: 11 }
                            }
                            MouseArea {
                                anchors.fill: parent
                                hoverEnabled: true
                                onPositionChanged: mouse => {
                                    const p = mapToItem(null, mouse.x, mouse.y);
                                    if (root.mx >= 0 && (Math.abs(p.x - root.mx) > 1 || Math.abs(p.y - root.my) > 1)) {
                                        list.picked = true;
                                        list.currentIndex = row.index;
                                    }
                                    root.mx = p.x;
                                    root.my = p.y;
                                }
                                onClicked: root.launch(row.modelData)
                            }
                        }
                    }
                }
            }
        }
    }
}
