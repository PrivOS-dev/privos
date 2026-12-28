import QtQuick
import QtQuick.Layouts
import Quickshell

// Network and Tor: where the machine stands, and (in the Gateway desktop) the controls of Tor.
ColumnLayout {
    id: page
    spacing: 14

    property bool showAll: false            // the Wi-Fi list shows the strongest 8 networks, or all
    property bool hiddenOpen: false         // the fields for a network that does not announce its name

    // the Wi-Fi card asks the helper often while this page is open (and scans once when it opens)
    Binding { target: Wifi; property: "wanted"; value: Session.settingsOpen }

    function pick(n) {
        if (n.security === "open" || n.known) { Wifi.askSsid = ""; Wifi.connectTo(n.ssid, "", false); }
        else Wifi.askSsid = n.ssid;
    }
    function connectWith(name, password, hidden) {
        if (name === "" || (password !== "" && (password.length < 8 || password.length > 63))) {
            Wifi.message = name === "" ? I18n.tr("That network name is not valid.") : I18n.tr("A Wi-Fi password has 8 to 63 characters.");
            Wifi.messageBad = true;
            return;
        }
        Wifi.connectTo(name, password, hidden);
    }

    readonly property string modeText: Sys.netMode === "gateway"
        ? I18n.tr("Behind a gateway VM: it is the only way out.")
        : I18n.tr("Stand-alone: this computer runs Tor itself, and a firewall lets out nothing but Tor and the VPN.")

    SetCard {
        title: I18n.tr("Status")
        SetRow {
            title: I18n.tr("Connection")
            hint: page.modeText + (Sys.netWait ? " " + I18n.tr("Tor is not connected at the moment: until it is, nothing gets out through it.") : "")
            T { text: Sys.netText; color: Sys.netColor }
        }
        SetRow {
            title: I18n.tr("Kind of session")
            T { text: Role.priv ? I18n.tr("Private") : Role.gateway ? I18n.tr("Gateway desktop") : I18n.tr("Normal desktop"); color: Role.priv ? Theme.pink : Role.gateway ? Theme.teal : Theme.sub }
        }
        SetRow {
            visible: Role.gateway
            title: I18n.tr("Tor")
            hint: Gateway.phase === "online" ? Gateway.circuits + " " + I18n.tr("Circuits") + ", " + Gateway.streams + " " + I18n.tr("Streams")
                  : Gateway.phase === "connecting" && Gateway.progress < 25 ? I18n.tr("Stuck at the start? Check the clock in Language and time: Tor refuses a clock that is wrong by a few hours.") : ""
            T {
                text: Gateway.phase === "online" ? I18n.tr("Tor connected")
                      : Gateway.phase === "connecting" ? I18n.tr("Connecting to Tor") + " " + Gateway.progress + " %"
                      : Gateway.phase === "cut" ? I18n.tr("Tor has no connection")
                      : Gateway.phase === "down" ? I18n.tr("Tor is not running") : I18n.tr("Starting ...")
                color: Gateway.phase === "online" ? Theme.green : Theme.amber
            }
        }
    }

    // ------------------------------------------------------------------ Wi-Fi (only on a computer that has it)
    SetCard {
        title: I18n.tr("Wi-Fi")
        visible: Wifi.hardware

        T {
            visible: !Wifi.access
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.sub
            text: Role.priv ? I18n.tr("Wi-Fi can only be changed in the normal session.") : I18n.tr("The Wi-Fi service does not answer.")
        }
        SetRow {
            visible: Wifi.access
            title: I18n.tr("Wi-Fi")
            hint: Wifi.stateText
            SetSwitch {
                checked: Wifi.powered
                enabled: Wifi.rfkill !== "hard" && !Wifi.busy
                onToggled: value => Wifi.setPowered(value)
            }
        }
        SetRow {
            visible: Wifi.access && Wifi.powered && Wifi.state === "connected"
            title: Wifi.ssid
            hint: I18n.tr("Signal") + ": " + Wifi.bars + " / 4"
            GwButton { label: I18n.tr("Disconnect"); tint: Theme.amber; onClicked: Wifi.disconnectNow() }
        }

        // a new network asks for its password here (not inside the list: the list is renewed every few seconds)
        Rectangle {
            id: askBox
            visible: Wifi.access && Wifi.askSsid !== ""
            Layout.fillWidth: true
            implicitHeight: askCol.implicitHeight + 24
            radius: Theme.radius
            color: Theme.bg
            border.color: Theme.edge
            function go() { page.connectWith(Wifi.askSsid, askField.text, false); askField.text = ""; }
            onVisibleChanged: if (visible) { askField.text = ""; askField.input.forceActiveFocus(); }
            ColumnLayout {
                id: askCol
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12 }
                spacing: 8
                T { Layout.fillWidth: true; text: I18n.tr("Password for") + " " + Wifi.askSsid; elide: Text.ElideRight }
                RowLayout {
                    spacing: 8
                    GwField {
                        id: askField
                        Layout.fillWidth: true
                        secret: true
                        focusColor: Theme.accent
                        placeholder: I18n.tr("password")
                        onAccepted: askBox.go()
                        onCancelled: Wifi.askSsid = ""
                    }
                    GwButton { label: I18n.tr("Connect"); tint: Theme.accent; onClicked: askBox.go() }
                    GwButton { label: I18n.tr("Cancel"); tint: Theme.amber; onClicked: Wifi.askSsid = "" }
                }
            }
        }

        ColumnLayout {
            visible: Wifi.access && Wifi.powered
            Layout.fillWidth: true
            spacing: 6

            T {
                visible: Wifi.networks.length === 0
                Layout.fillWidth: true
                color: Theme.dim
                text: Wifi.searching ? I18n.tr("Searching ...") : I18n.tr("No networks found.")
            }
            Repeater {
                model: page.showAll ? Wifi.networks : Wifi.networks.slice(0, 8)
                Rectangle {
                    id: net
                    required property var modelData
                    Layout.fillWidth: true
                    implicitHeight: 40
                    radius: Theme.radius
                    color: modelData.connected ? Theme.tint(0.16) : Theme.bg
                    border.color: Theme.edge
                    RowLayout {
                        anchors { fill: parent; leftMargin: 12; rightMargin: 8 }
                        spacing: 10
                        T { text: Theme.iconWifi[net.modelData.bars - 1]; color: net.modelData.connected ? Theme.green : Theme.soft }
                        T { Layout.fillWidth: true; text: net.modelData.ssid; elide: Text.ElideRight }
                        T { visible: net.modelData.security !== "open"; text: Theme.iconLock; color: Theme.dim }
                        T { visible: net.modelData.known && !net.modelData.connected; text: I18n.tr("saved"); color: Theme.dim; font.pixelSize: 11 }
                        T { visible: net.modelData.connected; text: I18n.tr("connected"); color: Theme.green; font.pixelSize: 11 }
                        GwButton {
                            visible: !net.modelData.connected
                            label: I18n.tr("Connect")
                            tint: Theme.accent
                            opacity: Wifi.busy ? 0.4 : 1
                            onClicked: if (!Wifi.busy) page.pick(net.modelData)
                        }
                        GwButton {
                            visible: net.modelData.known
                            label: I18n.tr("Forget")
                            tint: Theme.amber
                            opacity: Wifi.busy ? 0.4 : 1
                            onClicked: if (!Wifi.busy) Wifi.forget(net.modelData.ssid)
                        }
                    }
                }
            }
            RowLayout {
                spacing: 8
                GwButton {
                    visible: Wifi.networks.length > 8 && !page.showAll
                    label: I18n.tr("Show all") + " (" + Wifi.networks.length + ")"
                    tint: Theme.accent
                    onClicked: page.showAll = true
                }
                GwButton { label: Wifi.searching ? I18n.tr("Searching ...") : I18n.tr("Search again"); tint: Theme.accent; onClicked: Wifi.search() }
                GwButton { label: I18n.tr("Hidden network"); tint: Theme.accent; onClicked: page.hiddenOpen = !page.hiddenOpen }
            }

            // a network that does not announce its name
            Rectangle {
                visible: page.hiddenOpen
                Layout.fillWidth: true
                implicitHeight: hidCol.implicitHeight + 24
                radius: Theme.radius
                color: Theme.bg
                border.color: Theme.edge
                ColumnLayout {
                    id: hidCol
                    anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12 }
                    spacing: 8
                    GwField { id: hidName; Layout.fillWidth: true; focusColor: Theme.accent; placeholder: I18n.tr("Name of the network") }
                    RowLayout {
                        spacing: 8
                        GwField {
                            id: hidPass
                            Layout.fillWidth: true
                            secret: true
                            focusColor: Theme.accent
                            placeholder: I18n.tr("password") + " (" + I18n.tr("empty: an open network") + ")"
                            onAccepted: { page.connectWith(hidName.text, hidPass.text, true); hidPass.text = ""; }
                        }
                        GwButton {
                            label: I18n.tr("Connect")
                            tint: Theme.accent
                            onClicked: { page.connectWith(hidName.text, hidPass.text, true); hidPass.text = ""; }
                        }
                    }
                }
            }
        }

        T {
            visible: Wifi.busy
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.amber
            text: Wifi.busyWhat !== "" ? Wifi.busyWhat : I18n.tr("Working ...")
        }
        T {
            visible: Wifi.message !== ""
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Wifi.messageBad ? Theme.red : Theme.green
            text: Wifi.message
        }
        T {
            visible: Wifi.access
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.dim
            font.pixelSize: 11
            text: I18n.tr("A saved network is remembered on this computer; Forget removes it with its password. Networks that want a sign-in on a web page first (hotels, cafés) do not work here: nothing gets out except Tor and the VPN. The hotspot of a phone does.")
        }
    }

    SetCard {
        title: I18n.tr("Tor")
        visible: Role.gateway
        SetRow {
            title: I18n.tr("New identity")
            hint: I18n.tr("New circuits for new connections: sites cannot tell that it is the same person.")
            GwButton { label: I18n.tr("New identity"); tint: Theme.teal; onClicked: Gateway.newIdentity() }
        }
        SetRow {
            title: I18n.tr("Restart Tor")
            GwButton { label: I18n.tr("Restart Tor"); tint: Theme.amber; onClicked: Gateway.restartTor() }
        }
        T {
            visible: Gateway.message !== ""
            Layout.fillWidth: true
            text: Gateway.message
            color: Gateway.messageBad ? Theme.red : Theme.green
            wrapMode: Text.Wrap
        }
        T {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.dim
            font.pixelSize: 11
            text: I18n.tr("Which apps go through Tor, the bridges and the Tor log are on the Gateway desktop: an empty workspace shows them.")
        }
    }

    SetCard {
        title: I18n.tr("Apps")
        visible: !Role.priv
        SetRow {
            title: I18n.tr("Through Tor, the VPN or not at all")
            hint: I18n.tr("Everything goes through Tor, as long as you do not choose something else for an app.")
            GwButton { label: I18n.tr("Choose"); tint: Theme.accent; onClicked: Session.settingsPage = "apps" }
        }
    }
}
