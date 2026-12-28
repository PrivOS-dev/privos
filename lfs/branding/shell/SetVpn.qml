import QtQuick
import QtQuick.Layouts
import Quickshell

// A VPN in front of Tor: Mullvad with its account number, or the WireGuard file of another provider.
ColumnLayout {
    id: page
    spacing: 14

    property string pending: ""             // "on", "off" or "forget": waits for root's password
    property string file: Vpn.files.length > 0 ? Vpn.files[0] : ""
    readonly property bool usable: Vpn.access && Vpn.mode !== "gateway"

    // ---- Mullvad's servers: what is set (as far as it can be seen in the settings of the VPN, the rest is remembered), and what is chosen here for the next "Apply"
    readonly property var kept: Prefs.get("mullvad", {})
    readonly property var base: ({ place: kept.place ?? "", server: kept.server ?? "", own: kept.own === true, two: Vpn.mullvad && Vpn.entry !== "", entry: kept.entry ?? "",
                                   port: Vpn.mullvad && Vpn.entry === "" && Vpn.port !== 51820 ? Vpn.port : 0, block: Vpn.mullvad ? Vpn.blocks : [] })
    property var wish: null
    readonly property var w: wish ?? base
    readonly property bool changed: wish !== null && JSON.stringify(wish) !== JSON.stringify(base)
    property bool otherPort: false          // a port of one's own is typed in
    readonly property bool portBad: otherPort && !w.two && !(w.port > 0 && (Vpn.ports.length === 0 || Vpn.ports.some(r => w.port >= r[0] && w.port <= r[1])))
    function want(change) { wish = Object.assign({}, w, change); }
    function args(keep) {
        return [w.server !== "" ? w.server : w.place !== "" ? w.place : "any", "--entry", w.two ? (w.entry !== "" ? w.entry : "any") : "no", "--port", w.port > 0 && !w.two ? String(w.port) : "auto",
                "--block", w.block.length > 0 ? w.block.join(",") : "none"].concat(w.own ? ["--own"] : [], keep ? ["--keep"] : []);
    }
    Connections { target: Vpn; function onApplied() { page.wish = null; page.otherPort = false; } }

    function placeList(own) {
        const have = {}, out = [{ value: "", label: I18n.tr("Any place") }];
        for (const s of Vpn.servers) if (s.own || !own) have[s.country + "/" + s.city] = have[s.country + "/"] = true;
        let last = "";
        for (const p of Vpn.places) {
            if (!have[p.country + "/" + p.city]) continue;
            if (p.country !== last) out.push({ value: p.country, label: p.country });
            if (p.city !== "") out.push({ value: p.city + ", " + p.country, label: "  " + p.city });
            last = p.country;
        }
        return out;
    }
    readonly property var serverList: [{ value: "", label: I18n.tr("Any server there") }].concat(Vpn.servers.filter(s => (s.own || !w.own) && (s.hop || !w.two)
        && (w.place === s.country || w.place === s.city + ", " + s.country)).map(s => ({ value: s.name, label: s.name + (s.own ? "" : "  (" + I18n.tr("rented") + ")") })))

    // the page asks how the tunnel is doing only while it is open
    Binding { target: Vpn; property: "wanted"; value: Session.settingsOpen }

    SetCard {
        title: I18n.tr("VPN in front of Tor")
        T {
            visible: Vpn.asked && !page.usable
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.sub
            text: Vpn.access ? Vpn.reasonOf("gateway") : Vpn.reasonOf("no-service")
        }
        SetRow {
            visible: page.usable
            title: "VPN"
            hint: Vpn.stateText
            SetSwitch {
                checked: Vpn.on
                enabled: Vpn.set && !Vpn.busy
                onToggled: value => { page.pending = value ? "on" : "off"; ask.grab(); }
            }
        }
        SetRow {
            visible: page.usable && Vpn.set && Vpn.entry !== ""
            title: I18n.tr("First server")
            hint: Vpn.entryPlace
            T { text: Vpn.entry; color: Theme.sub }
        }
        SetRow {
            visible: page.usable && Vpn.set
            title: Vpn.entry !== "" ? I18n.tr("Second server") : I18n.tr("Server")
            hint: Vpn.place
            T { text: Vpn.name; color: Vpn.alive ? Theme.green : Vpn.on ? Theme.amber : Theme.sub }
        }
        SetRow {
            visible: page.usable && Vpn.mullvad && Vpn.until !== ""
            title: I18n.tr("Account paid until")
            hint: I18n.tr("As it was when the VPN was set up.")
            T { text: new Date(Vpn.until + "T12:00:00").toLocaleDateString(Qt.locale(I18n.lang === "de" ? "de_DE" : "en_GB"), "d. MMMM yyyy"); color: Theme.sub }
        }
        SetRow {
            visible: page.usable && Vpn.on
            title: I18n.tr("Received / sent")
            T { text: (Vpn.rx / 1e6).toFixed(1) + " MB / " + (Vpn.tx / 1e6).toFixed(1) + " MB"; color: Theme.sub }
        }
        SetRow {
            visible: page.usable && Vpn.set
            title: I18n.tr("Delete the settings")
            hint: I18n.tr("The key of this computer is deleted with them.")
            GwButton { label: I18n.tr("Delete"); tint: Theme.amber; onClicked: { page.pending = "forget"; ask.grab(); } }
        }
        T {
            visible: page.pending !== ""
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: page.pending === "on" ? I18n.tr("Switch the VPN on: Tor loses its connections for a moment.")
                  : page.pending === "off" ? I18n.tr("Switch the VPN off: the network you are in sees Tor again.")
                  : I18n.tr("Delete the settings of the VPN: the network you are in sees Tor again.")
        }
        RootPassword {
            id: ask
            ready: !Vpn.busy
            visible: page.pending !== ""
            label: I18n.tr("OK")
            onDone: password => { Vpn.run(page.pending, [], [password]); page.pending = ""; }
            onCancelled: page.pending = ""
        }
        T {
            visible: Vpn.busy || Vpn.message !== ""
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Vpn.busy ? Theme.amber : Vpn.messageBad ? Theme.red : Theme.green
            text: Vpn.busy ? Vpn.busyWhat : Vpn.message
        }
        Note {
            text: I18n.tr("The network you are in and your internet provider see a VPN then, and not that you use Tor. The VPN company sees your address and that you use Tor, but not what you do in it. If the VPN fails, nothing gets out until it is back or you switch it off. Single apps can use the VPN without Tor (Settings > Apps): the servers they talk to see its address then, not yours.")
        }
    }

    SetCard {
        visible: page.usable
        title: "Mullvad"
        SetRow {
            title: page.w.two ? I18n.tr("Place of the second server") : I18n.tr("Place")
            hint: Vpn.places.length === 0 ? I18n.tr("The list comes from Mullvad, through Tor.") : ""
            GwButton { visible: Vpn.places.length === 0; label: Vpn.loading ? I18n.tr("Loading ...") : I18n.tr("Load the list"); tint: Theme.accent; onClicked: Vpn.loadPlaces() }
            SetDropdown {
                visible: Vpn.places.length > 0
                options: page.placeList(page.w.own)
                current: page.w.place
                placeholder: page.w.place
                minWidth: 240
                onPicked: value => page.want({ place: value, server: "" })
            }
        }
        SetRow {
            visible: Vpn.places.length > 0 && page.w.place !== ""
            title: I18n.tr("Server")
            SetDropdown {
                options: page.serverList
                current: page.w.server
                placeholder: page.w.server
                minWidth: 240
                onPicked: value => page.want({ server: value })
            }
        }
        SetRow {
            title: I18n.tr("Only servers that belong to Mullvad")
            hint: I18n.tr("The others are rented.")
            SetSwitch { checked: page.w.own; onToggled: value => page.want({ own: value, server: "" }) }
        }
        SetRow {
            title: I18n.tr("Two servers in a row (multihop)")
            hint: I18n.tr("The first one sees your address and not where it goes, the second one sees where it goes and not your address. A little slower.")
            SetSwitch { checked: page.w.two; onToggled: value => page.want({ two: value }) }
        }
        SetRow {
            visible: page.w.two && Vpn.places.length > 0
            title: I18n.tr("Place of the first server")
            SetDropdown {
                options: page.placeList(page.w.own)
                current: page.w.entry
                placeholder: page.w.entry
                minWidth: 240
                onPicked: value => page.want({ entry: value })
            }
        }
        SetRow {
            visible: !page.w.two
            title: I18n.tr("Port")
            hint: page.otherPort && Vpn.ports.length > 0 ? I18n.tr("Mullvad has %1.").replace("%1", Vpn.ports.map(r => r[0] === r[1] ? r[0] : r[0] + "-" + r[1]).join(", "))
                  : I18n.tr("If a network blocks the VPN, 53 or 123 often work.")
            GwField {
                visible: page.otherPort
                implicitWidth: 90
                focusColor: page.portBad ? Theme.red : Theme.accent
                input.maximumLength: 5
                input.validator: IntValidator { bottom: 1; top: 65535 }
                onTextChanged: if (visible) page.want({ port: parseInt(text) || 0 })
                onVisibleChanged: if (visible) { text = page.w.port > 0 ? page.w.port : ""; input.forceActiveFocus(); }
            }
            SetChoice {
                options: [{ value: 0, label: I18n.tr("Automatic") }, { value: 53, label: "53" }, { value: 123, label: "123" }, { value: -1, label: I18n.tr("Another one") }]
                current: page.otherPort || [0, 53, 123].indexOf(page.w.port) < 0 ? -1 : page.w.port
                onPicked: value => { page.otherPort = value === -1; if (value !== -1) page.want({ port: value }); }
            }
        }
        SetRow {
            title: I18n.tr("Block")
            hint: I18n.tr("For apps that use the VPN. The other ones ask Tor for names, and Tor blocks nothing.")
        }
        Flow {
            Layout.fillWidth: true
            spacing: 6
            Repeater {
                model: [{ id: "ads", label: I18n.tr("Ads") }, { id: "trackers", label: I18n.tr("Trackers") }, { id: "malware", label: I18n.tr("Malware") },
                        { id: "adult", label: I18n.tr("Adult content") }, { id: "gambling", label: I18n.tr("Gambling") }, { id: "social", label: I18n.tr("Social media") }]
                Rectangle {
                    id: kind
                    required property var modelData
                    readonly property bool on: page.w.block.indexOf(modelData.id) >= 0
                    implicitWidth: kindText.implicitWidth + 24
                    implicitHeight: 28
                    radius: Theme.radius
                    color: on ? Theme.tint(0.30) : kindArea.containsMouse ? Theme.line : Theme.bg
                    border { width: 1; color: on ? Theme.soft : Theme.edge }
                    T { id: kindText; anchors.centerIn: parent; text: kind.modelData.label; font.pixelSize: 12; color: kind.on ? Theme.text : Theme.sub }
                    MouseArea {
                        id: kindArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: page.want({ block: Vpn.kinds.filter(k => (page.w.block.indexOf(k) >= 0) !== (k === kind.modelData.id)) })
                    }
                }
            }
        }
        GwField {
            id: account
            visible: !Vpn.mullvad
            Layout.fillWidth: true
            secret: true
            focusColor: Theme.accent
            placeholder: I18n.tr("Mullvad account number (16 digits)")
        }
        RootPassword {
            visible: !Vpn.mullvad
            ready: account.text !== "" && !Vpn.busy && !page.portBad
            label: I18n.tr("Set up")
            onDone: password => { Vpn.run("mullvad", page.args(false), [account.text, password], page.w); account.text = ""; }
        }
        RootPassword {
            visible: Vpn.mullvad
            ready: !Vpn.busy && !page.portBad
            label: page.changed || page.w.server !== "" ? I18n.tr("Apply") : I18n.tr("Another server")
            onDone: password => Vpn.run("server", page.args(page.changed), [password], page.w)
        }
        Note {
            text: Vpn.mullvad ? page.changed ? I18n.tr("root's password applies what is chosen here. The key of this computer stays the same.")
                                             : I18n.tr("Another server in the place you choose. The key of this computer stays the same.")
                  : I18n.tr("You need an account with time on it. Its number is used once, to register a new key for this computer, and is not stored. Mullvad is asked through Tor: Tor has to be connected, and Mullvad does not see your address until the VPN is on.")
        }
    }

    SetCard {
        visible: page.usable
        title: I18n.tr("Another provider")
        SetRow {
            title: I18n.tr("WireGuard file")
            hint: Vpn.files.length === 0 ? I18n.tr("Put the .conf file of your provider into your home folder or into Downloads.") : ""
            SetDropdown {
                visible: Vpn.files.length > 0
                options: Vpn.files.map(f => ({ value: f, label: f.slice(f.lastIndexOf("/") + 1) }))
                current: page.file
                minWidth: 240
                onPicked: value => page.file = value
            }
        }
        RootPassword {
            visible: Vpn.files.length > 0
            ready: page.file !== "" && !Vpn.busy
            label: I18n.tr("Import")
            onDone: password => Vpn.run("import", [page.file], [password])
        }
        Note { text: I18n.tr("Only WireGuard, only IPv4, and only a VPN that carries everything. The file has a secret key in it: delete it after the import.") }
    }
}
