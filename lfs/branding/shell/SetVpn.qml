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

    // ---- Mullvad's servers: what is set (the places as they were chosen are remembered, the rest can be seen in the settings of the VPN), and what is chosen
    // here for the next "Apply". way: the servers in their order, [{ place, server: "" = any there, now: the server that is there at the moment }]
    readonly property int most: w.daita || w.port > 0 ? 15 : 16             // 8 tunnels with two servers in each (vpn-net says why); with these two the first server has one for itself
    readonly property var kept: {
        const k = Prefs.get("mullvad", {});
        return k.way ? k : { way: (k.two ? [{ place: k.entry ?? "", server: "" }] : []).concat([{ place: k.place ?? "", server: k.server ?? "" }]), own: k.own === true };       // (as it was remembered before)
    }
    readonly property var base: {
        const now = Vpn.mullvad ? Vpn.route : [];
        const same = now.length === 0 || kept.way.length === now.length && now.every((r, i) => ["", r.place, r.place.slice(r.place.indexOf(", ") + 2)].indexOf(kept.way[i].place) >= 0);
        return { way: (same ? kept.way : now.map(r => ({ place: r.place, server: "" }))).map((h, i) => ({ place: h.place, server: h.server, now: i < now.length ? now[i].name : "" })),
                 own: kept.own === true, daita: Vpn.mullvad && Vpn.daita !== "", port: Vpn.mullvad ? Vpn.chosenPort : 0, block: Vpn.mullvad ? Vpn.blocks : [] };
    }
    property var wish: null
    readonly property var w: wish ?? base
    readonly property bool changed: wish !== null && JSON.stringify(wish) !== JSON.stringify(base)
    property bool otherPort: false          // a port of one's own is typed in
    readonly property bool portBad: otherPort && !(w.port > 0 && (Vpn.ports.length === 0 || Vpn.ports.some(r => w.port >= r[0] && w.port <= r[1])))
    Connections { target: Vpn; function onApplied() { page.wish = null; page.otherPort = false; } }

    readonly property bool knowsDaita: Vpn.servers.some(s => s.daita)        // (only the list of Mullvad's website says which ones have it)
    function allowed(s, i, w) { return (s.own || !w.own) && (s.daita || i > 0 || !w.daita || !knowsDaita); }
    function within(s, place) { return place === "" || place === s.country || place === s.city + ", " + s.country; }
    // a change; a place or a server that does not fit to it (it is rented, or has no DAITA) goes back to "any"
    function want(change) {
        const n = Object.assign({}, w, change);
        if (Vpn.servers.length > 0)
            n.way = n.way.map((h, i) => {
                const there = Vpn.servers.filter(s => allowed(s, i, n) && within(s, h.place));
                return there.length === 0 ? { place: "", server: "", now: h.now } : h.server !== "" && !there.some(s => s.name === h.server) ? { place: h.place, server: "", now: h.now } : h;
            });
        wish = n;
    }
    function wantHop(i, change) { want({ way: w.way.map((h, j) => j === i ? Object.assign({ now: h.now }, change) : h) }); }
    function add() { want({ way: w.way.concat([{ place: "", server: "", now: "" }]) }); }
    function remove(i) { want({ way: w.way.filter((h, j) => j !== i) }); }
    function up(i) { const way = w.way.slice(); way.splice(i - 1, 2, way[i], way[i - 1]); want({ way: way }); }
    function args(keep) {
        return w.way.map(h => h.server !== "" ? h.server : h.place !== "" ? h.place : "any").concat(["--port", w.port > 0 ? String(w.port) : "auto", "--daita", w.daita ? "on" : "off",
                "--block", w.block.length > 0 ? w.block.join(",") : "none"], w.own ? ["--own"] : [], keep ? ["--now", w.way.map(h => h.now !== "" ? h.now : "-").join(",")] : []);
    }
    function remember() { return { way: w.way.map(h => ({ place: h.place, server: h.server })), own: w.own }; }

    function placeList(i) {
        const have = {}, out = [{ value: "", label: I18n.tr("Any place") }];
        for (const s of Vpn.servers) if (allowed(s, i, w)) have[s.country + "/" + s.city] = have[s.country + "/"] = true;
        let last = "";
        for (const p of Vpn.places) {
            if (!have[p.country + "/" + p.city]) continue;
            if (p.country !== last) out.push({ value: p.country, label: p.country });
            if (p.city !== "") out.push({ value: p.city + ", " + p.country, label: "  " + p.city });
            last = p.country;
        }
        return out;
    }
    function serverList(i) {
        const place = w.way[i]?.place ?? "";
        return [{ value: "", label: I18n.tr("Any server there") }].concat(Vpn.servers.filter(s => allowed(s, i, w) && within(s, place) && !w.way.some((h, j) => j !== i && h.server === s.name))
            .map(s => ({ value: s.name, label: s.name + (s.own ? "" : "  (" + I18n.tr("rented") + ")") })));
    }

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
        Flow {                              // the way: this computer, every server, Tor
            visible: page.usable && Vpn.set
            Layout.fillWidth: true
            spacing: 6
            Repeater {
                model: [{ top: I18n.tr("This computer"), sub: "", tunnel: -1 }].concat(Vpn.route.map(r => ({ top: r.place !== "" ? r.place.split(", ")[0] : r.name, sub: r.place !== "" ? r.name : "", tunnel: r.tunnel })),
                                                                                         [{ top: "Tor", sub: "", tunnel: -1 }])
                Row {
                    id: stop
                    required property var modelData
                    required property int index
                    spacing: 6
                    T { visible: stop.index > 0; height: 40; text: "→"; color: Theme.dim }
                    Rectangle {
                        width: names.implicitWidth + 20
                        height: 40
                        radius: Theme.radius
                        color: Theme.bg
                        border { width: 1; color: stop.modelData.tunnel < 0 || !Vpn.on ? Theme.edge : Vpn.answers(stop.modelData.tunnel) ? Theme.green : Theme.amber }
                        Column {
                            id: names
                            anchors.centerIn: parent
                            T { anchors.horizontalCenter: parent.horizontalCenter; text: stop.modelData.top; font.pixelSize: 12; color: stop.modelData.tunnel < 0 ? Theme.sub : Theme.text }
                            T { anchors.horizontalCenter: parent.horizontalCenter; visible: text !== ""; text: stop.modelData.sub; font.pixelSize: 10; color: Theme.dim }
                        }
                    }
                }
            }
        }
        SetRow {
            visible: page.usable && Vpn.on && Vpn.daita !== ""
            title: "DAITA"
            hint: Vpn.daita === "on" ? I18n.tr("Every packet to the first server has the same size, and there are dummies between them.") : ""
            T {
                text: Vpn.daita === "on" ? I18n.tr("%1 MB more").arg((Vpn.extra / 1e6).toFixed(1)) : Vpn.daita === "refused" || Vpn.daita === "broken" ? I18n.tr("does not work") : I18n.tr("waits for the server")
                color: Vpn.daita === "on" ? Theme.sub : Theme.amber
            }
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
            title: I18n.tr("Servers, one behind the other")
            hint: page.w.way.length < 2 ? I18n.tr("Your data takes this way. With several servers (multihop), none of them sees both your address and where it goes. Each one makes it slower.")
                  : I18n.tr("The first one sees your address, but not where it goes. From outside only the last one can be seen. Each one makes it slower.")
            GwButton { visible: Vpn.places.length === 0; label: Vpn.loading ? I18n.tr("Loading ...") : I18n.tr("Load the list"); tint: Theme.accent; onClicked: Vpn.loadPlaces() }
        }
        Repeater {
            model: page.w.way.length        // (a number: a row stays as it is, with its list open, when something in it changes)
            RowLayout {
                id: hop
                required property int index
                readonly property var h: page.w.way[index] ?? ({ place: "", server: "", now: "" })
                Layout.fillWidth: true
                spacing: 8
                T { Layout.alignment: Qt.AlignTop; Layout.preferredWidth: 20; Layout.preferredHeight: 30; text: hop.index + 1; color: Theme.sub }
                SetDropdown {
                    Layout.alignment: Qt.AlignTop
                    options: page.placeList(hop.index)
                    current: hop.h.place
                    placeholder: hop.h.place
                    minWidth: 210
                    onPicked: value => page.wantHop(hop.index, { place: value, server: "", now: "" })
                }
                SetDropdown {
                    Layout.alignment: Qt.AlignTop
                    visible: hop.h.place !== "" || hop.h.server !== ""
                    options: page.serverList(hop.index)
                    current: hop.h.server
                    placeholder: hop.h.server
                    minWidth: 230
                    onPicked: value => page.wantHop(hop.index, { place: hop.h.place, server: value })
                }
                Item { Layout.fillWidth: true }
                GwButton { Layout.alignment: Qt.AlignTop; visible: hop.index > 0; label: "↑"; tint: Theme.accent; onClicked: page.up(hop.index) }
                GwButton { Layout.alignment: Qt.AlignTop; visible: page.w.way.length > 1; label: "×"; tint: Theme.amber; onClicked: page.remove(hop.index) }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            GwButton { visible: page.w.way.length < page.most; label: "+ " + I18n.tr("Another server behind it"); tint: Theme.accent; onClicked: page.add() }
            Note {
                visible: page.w.way.length > 2
                text: page.w.way.length >= page.most ? I18n.tr("More do not fit behind each other.")
                      : I18n.tr("All of them belong to one company: more than two help against somebody who watches single servers, not against Mullvad itself.")
            }
        }
        SetRow {
            title: "DAITA"
            hint: I18n.tr("Every packet to the first server gets the same size, and there are dummies between them: nobody on the line can tell from the pattern what you do. Needs more data, and only some servers have it.")
            SetSwitch { checked: page.w.daita; onToggled: value => page.want({ daita: value }) }
        }
        SetRow {
            title: I18n.tr("Only servers that belong to Mullvad")
            hint: I18n.tr("The others are rented.")
            SetSwitch { checked: page.w.own; onToggled: value => page.want({ own: value }) }
        }
        SetRow {
            title: page.w.way.length > 1 ? I18n.tr("Port of the first server") : I18n.tr("Port")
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
            onDone: password => { Vpn.run("mullvad", page.args(false), [account.text, password], page.remember()); account.text = ""; }
        }
        RootPassword {
            visible: Vpn.mullvad
            ready: !Vpn.busy && !page.portBad
            label: page.changed || page.w.way.every(h => h.server !== "") ? I18n.tr("Apply") : page.w.way.length > 1 ? I18n.tr("Other servers") : I18n.tr("Another server")
            onDone: password => Vpn.run("server", page.args(page.changed), [password], page.remember())
        }
        Note {
            text: Vpn.mullvad ? page.changed ? I18n.tr("root's password applies what is chosen here. The key of this computer stays the same.")
                                             : I18n.tr("Another server in every place that is chosen here. The key of this computer stays the same.")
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
