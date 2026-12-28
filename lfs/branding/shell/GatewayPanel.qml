import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Widgets

// The content of the Gateway desktop: the Tor control centre. It shows what Tor is doing, and which app uses Tor, the VPN or nothing. (GatewayDesktop.qml puts it into a window below all others.)
Item {
    id: win

    property bool showLog: false

    function bytes(n) {
        if (n < 1024) return Math.round(n) + " B";
        if (n < 1048576) return (n / 1024).toFixed(1) + " KB";
        if (n < 1073741824) return (n / 1048576).toFixed(1) + " MB";
        return (n / 1073741824).toFixed(2) + " GB";
    }
    function rate(n) { return bytes(n) + "/s"; }
    function stateColor() {
        const p = Gateway.phase;
        return p === "online" ? Theme.green : (p === "connecting" || p === "wait" || p === "cut") ? Theme.amber : Theme.red;
    }
    function stateText() {
        const p = Gateway.phase;
        if (p === "online") return I18n.tr("Tor connected");
        if (p === "cut") return I18n.tr("Tor has no connection");
        if (p === "connecting") return I18n.tr("Connecting to Tor") + " " + Gateway.progress + " %";
        if (p === "wait") return I18n.tr("Starting ...");
        if (p === "offline") return I18n.tr("gateway service not running");
        return I18n.tr("Tor is not running");
    }

    Flickable {
        id: flick
        anchors { fill: parent; topMargin: Theme.bar + 32; leftMargin: 28; rightMargin: 28; bottomMargin: 20 }
        contentWidth: width
        contentHeight: page.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: page
            width: Math.min(flick.width, 1240)
            x: Math.max(0, (flick.width - width) / 2)
            spacing: 14

            // ---- header: state and actions, bootstrap bar, numbers
            GwCard {
                Layout.fillWidth: true
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12
                    Rectangle { width: 14; height: 14; radius: Theme.radius; color: win.stateColor(); Layout.alignment: Qt.AlignVCenter }
                    T {
                        Layout.fillWidth: true
                        text: win.stateText()
                        elide: Text.ElideRight
                        font.pixelSize: 20
                        font.weight: Font.DemiBold
                        color: win.stateColor()
                    }
                    GwButton { label: I18n.tr("New identity"); onClicked: Gateway.newIdentity() }
                    GwButton { label: I18n.tr("Restart Tor"); tint: Theme.amber; onClicked: Gateway.restartTor() }
                }
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 6
                    radius: Theme.radius
                    color: Theme.line
                    Rectangle {
                        width: parent.width * (Gateway.established ? 1 : Gateway.progress / 100)
                        height: parent.height
                        radius: Theme.radius
                        color: win.stateColor()
                        Behavior on width { NumberAnimation { duration: 300 } }
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 18
                    T { visible: !Gateway.established && (Gateway.tor.summary ?? "") !== ""; text: Gateway.tor.summary ?? ""; color: Theme.amber }
                    T { text: I18n.tr("Circuits") + " " + Gateway.circuits; color: Theme.sub }
                    T { text: I18n.tr("Streams") + " " + Gateway.streams; color: Theme.sub }
                    T { text: "\u2193 " + win.rate(Gateway.downRate); color: Theme.sub }
                    T { text: "\u2191 " + win.rate(Gateway.upRate); color: Theme.sub }
                    T { visible: !!Gateway.tor.version; text: "Tor " + (Gateway.tor.version ?? ""); color: Theme.dim }
                }
                T {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    visible: Gateway.phase === "connecting" && Gateway.progress < 25
                    text: I18n.tr("Stuck at the start? Check the clock in Language and time: Tor refuses a clock that is wrong by a few hours.")
                    color: Theme.dim
                }
                T {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    visible: Gateway.message !== ""
                    text: Gateway.message
                    color: Gateway.messageBad ? Theme.red : Theme.green
                }
            }

            GridLayout {
                id: grid
                Layout.fillWidth: true
                columns: flick.width >= 900 ? 2 : 1
                columnSpacing: 14
                rowSpacing: 14
                readonly property real leftW: columns === 2 ? Math.round((width - columnSpacing) * 0.6) : width
                readonly property real rightW: columns === 2 ? width - columnSpacing - leftW : width

                // ---- the apps: through Tor, the VPN or not at all
                GwCard {
                    title: I18n.tr("Apps")
                    Layout.preferredWidth: grid.leftW
                    Layout.alignment: Qt.AlignTop

                    T {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        color: Theme.sub
                        font.pixelSize: 12
                        text: I18n.tr("Everything goes through Tor. An app can use the VPN instead: calls and downloads work then, and the servers it talks to see the address of the VPN, never yours. Without a VPN such an app has no internet. A change works at once.")
                    }
                    Flickable {
                        Layout.fillWidth: true
                        Layout.preferredHeight: Math.min(contentHeight, 9 * 42 - 2)      // more scrolls
                        contentHeight: appList.implicitHeight
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        AppList { id: appList; width: parent.width }
                    }
                }

                ColumnLayout {
                    Layout.preferredWidth: grid.rightW
                    Layout.alignment: Qt.AlignTop
                    spacing: 14

                    // ---- circuits (like Onion Circuits)
                    GwCard {
                        title: I18n.tr("Tor circuits")
                        Layout.fillWidth: true
                        T { visible: Gateway.circuitList.length === 0; text: I18n.tr("No circuit built yet"); color: Theme.dim }
                        Repeater {
                            model: Gateway.circuitList.slice(0, 5)
                            Flow {
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: 6
                                T { text: I18n.tr("you"); color: Theme.dim; font.pixelSize: 12 }
                                Repeater {
                                    model: modelData.hops
                                    RowLayout {
                                        required property var modelData
                                        required property int index
                                        spacing: 6
                                        T { text: "→"; color: Theme.dim; font.pixelSize: 12 }
                                        T {
                                            text: (modelData.nick || modelData.fp) + (modelData.cc ? " " + modelData.cc.toUpperCase() : "")
                                            font.pixelSize: 12
                                            color: index === 0 ? Theme.teal : (index === 2 ? Theme.soft : Theme.sub)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // ---- network and firewall
                    GwCard {
                        title: I18n.tr("Network and firewall")
                        Layout.fillWidth: true
                        T {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            text: I18n.tr("Internet") + (Gateway.uplink ? "   " + Gateway.uplink.name + "   " + (Gateway.uplink.ip || "-") : "")
                            color: Theme.sub
                        }
                        T {
                            visible: !!Gateway.uplink
                            text: Gateway.uplink ? "↓ " + win.bytes(Gateway.uplink.rx) + "    ↑ " + win.bytes(Gateway.uplink.tx) : ""
                        }
                        T {
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: Gateway.phase === "offline" ? Theme.iconShield + "  " + I18n.tr("Firewall status unknown")
                                : !Gateway.firewall ? Theme.iconShieldOff + "  " + I18n.tr("Firewall not loaded")
                                : Theme.iconShield + "  " + (Sys.vpn === "on" ? I18n.tr("Kill switch active: everything leaves through the VPN")
                                    : Sys.vpn === "broken" ? I18n.tr("Kill switch active: the settings of the VPN are damaged, nothing gets out")
                                    : I18n.tr("Kill switch active: only Tor may leave this computer"))
                            color: Gateway.phase === "offline" ? Theme.dim : !Gateway.firewall ? Theme.red : Sys.vpn === "broken" ? Theme.amber : Theme.green
                        }
                    }

                    // ---- bridges
                    GwCard {
                        title: I18n.tr("Bridges")
                        Layout.fillWidth: true
                        T {
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: I18n.tr("Only needed where Tor is blocked. One bridge per line: IP:port and fingerprint. Plain bridges only.")
                            color: Theme.sub
                            font.pixelSize: 12
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: 56
                            radius: Theme.radius
                            color: Theme.bg
                            border.color: edit.activeFocus ? Theme.teal : Theme.line
                            border.width: 1
                            T {
                                visible: edit.text === "" && !edit.activeFocus
                                anchors { left: parent.left; top: parent.top; margins: 8 }
                                text: "1.2.3.4:443 0123456789ABCDEF0123456789ABCDEF01234567"
                                color: Theme.dim
                                font.pixelSize: 12
                            }
                            TextEdit {
                                id: edit
                                anchors { fill: parent; margins: 8 }
                                color: Theme.text
                                selectionColor: Theme.accent
                                selectedTextColor: Theme.bg
                                font.family: Theme.font
                                font.pixelSize: 12
                                wrapMode: TextEdit.NoWrap
                                selectByMouse: true
                                clip: true
                                Component.onCompleted: Gateway.loadBridges()
                            }
                            Connections {
                                target: Gateway
                                function onBridgesChanged() { if (!edit.activeFocus) edit.text = Gateway.bridges.join("\n"); }
                            }
                        }
                        RowLayout {
                            spacing: 8
                            GwButton { label: I18n.tr("Apply"); onClicked: Gateway.applyBridges(edit.text) }
                            GwButton { label: I18n.tr("Remove all"); tint: Theme.amber; onClicked: { edit.text = ""; Gateway.clearBridges(); } }
                        }
                    }
                }
            }

            // ---- log
            GwButton {
                label: win.showLog ? I18n.tr("Hide the Tor log") : I18n.tr("Show the Tor log")
                Layout.alignment: Qt.AlignLeft
                onClicked: { win.showLog = !win.showLog; if (win.showLog) Gateway.loadLog(); }
            }
            GwCard {
                visible: win.showLog
                title: I18n.tr("Tor log")
                Layout.fillWidth: true
                T {
                    Layout.fillWidth: true
                    text: Gateway.logText
                    wrapMode: Text.WrapAnywhere
                    font.pixelSize: 11
                    color: Theme.sub
                }
            }
        }
    }
}
