import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland

// On every screen: its number for a moment ("Identify" in Settings > Displays), and the question "Keep these display
// settings?" with a countdown after a change (HyprConf goes back by itself when nobody answers). The question appears on ALL
// screens, so it is seen wherever there still is a picture; Enter keeps, Escape goes back.
Scope {
    id: root

    Timer { running: Session.identify; interval: 3500; onTriggered: Session.identify = false }

    Variants {
        model: Quickshell.screens

        Scope {
            id: one
            required property var modelData
            readonly property int number: {
                let n = 0;
                const mine = Screens.info(modelData.name);
                if (!mine) return 1;
                for (const m of Screens.monitors) if (m.id <= mine.id) n++;
                return n;
            }

            LazyLoader {
                active: Session.identify

                PanelWindow {
                    screen: one.modelData
                    anchors { top: true; left: true }
                    margins { top: 24; left: 24 }
                    exclusiveZone: 0
                    implicitWidth: 190
                    implicitHeight: 200
                    color: "transparent"
                    WlrLayershell.layer: WlrLayer.Overlay
                    WlrLayershell.namespace: "privos-identify"

                    Rectangle {
                        anchors.fill: parent
                        radius: Theme.radius
                        color: Theme.bg
                        border.color: Theme.accent
                        border.width: 3
                        ColumnLayout {
                            anchors.centerIn: parent
                            spacing: 0
                            T { Layout.alignment: Qt.AlignHCenter; text: String(one.number); font.pixelSize: 96; font.weight: Font.DemiBold; color: Theme.accent }
                            T { Layout.alignment: Qt.AlignHCenter; text: one.modelData.name; color: Theme.sub }
                        }
                    }
                }
            }

            LazyLoader {
                active: HyprConf.confirming

                PanelWindow {
                    screen: one.modelData
                    anchors { top: true; bottom: true; left: true; right: true }
                    exclusionMode: ExclusionMode.Ignore
                    color: "#99000000"
                    WlrLayershell.layer: WlrLayer.Overlay
                    WlrLayershell.namespace: "privos-display-confirm"
                    WlrLayershell.keyboardFocus: one.modelData.name === Screens.focusedName ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None

                    Item {
                        anchors.fill: parent
                        focus: true
                        Component.onCompleted: forceActiveFocus()
                        Keys.onReturnPressed: HyprConf.keepMonitors()
                        Keys.onEnterPressed: HyprConf.keepMonitors()
                        Keys.onEscapePressed: HyprConf.revertMonitors()

                        Rectangle {
                            anchors.centerIn: parent
                            width: Math.min(460, parent.width - 40)
                            height: card.implicitHeight + 40
                            radius: Theme.radius
                            color: Theme.bg
                            border.color: Theme.accent
                            border.width: 1

                            ColumnLayout {
                                id: card
                                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 22 }
                                spacing: 12
                                T { Layout.fillWidth: true; text: I18n.tr("Keep these display settings?"); font.pixelSize: 17; font.weight: Font.DemiBold; wrapMode: Text.Wrap }
                                T {
                                    Layout.fillWidth: true
                                    text: I18n.tr("If you do not answer, the old settings come back in") + " " + HyprConf.confirmLeft + "\u00A0s."
                                    color: Theme.sub
                                    wrapMode: Text.Wrap
                                }
                                RowLayout {
                                    spacing: 10
                                    GwButton { label: I18n.tr("Keep") + "  (Enter)"; tint: Theme.green; onClicked: HyprConf.keepMonitors() }
                                    GwButton { label: I18n.tr("Go back") + "  (Esc)"; tint: Theme.amber; onClicked: HyprConf.revertMonitors() }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
