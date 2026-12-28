import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Widgets

// Settings > Net watcher: which app talks to which server right now, and how much it sends and gets. One click takes its internet away.
// Every two seconds the root side (branding/apps/watch.py) sends a report through `privos-net watch`. That runs only while this page is open; nothing is written down.
ColumnLayout {
    id: page
    spacing: 14

    readonly property bool wanted: Session.settingsOpen
    property bool asked: false
    property string problem: ""             // why there is nothing to see
    property string mode: ""
    property var apps: ({})                 // id -> what the last report says about it
    property var order: []                  // the ids in the order they came: a row must not jump away under the mouse
    property var past: []                   // both speeds of all together: [down, up], the newest last
    property string open: ""                // the app that shows all of its servers
    readonly property int samples: 60
    readonly property int few: 4            // servers of an app before one asks for more
    readonly property var shown: order.filter(id => id !== "" && apps[id]).concat(order.indexOf("") >= 0 && apps[""] ? [""] : [])      // (the desktop itself: always the last one)

    readonly property var entries: { const m = {}; for (const a of DesktopEntries.applications.values) m[a.id] = a; return m; }
    function nameOf(id) { return id === "" ? I18n.tr("The desktop itself") : entries[id]?.name || id; }
    function size(n) {
        for (const u of ["B", "KB", "MB"]) {
            if (n < 1000) return (u === "B" || n >= 100 ? Math.round(n) : n.toFixed(1)) + " " + u;
            n /= 1000;
        }
        return n.toFixed(1) + " GB";
    }

    function read(line) {
        let o = null;
        try { o = JSON.parse(line); } catch (e) { return; }
        page.asked = true;
        page.problem = o.ok === true ? "" : ["no-service", "forbidden"].indexOf(o.error) >= 0 ? I18n.tr("This works only in the normal session.") : Net.reasonOf(o.error ?? "");
        if (o.ok !== true) return;
        page.mode = o.mode ?? "";
        const now = {}, ids = page.order.slice();
        let down = 0, up = 0;
        for (const a of o.apps) {
            now[a.id] = a;
            down += a.down_rate;
            up += a.up_rate;
            if ((a.running || a.servers.length > 0) && ids.indexOf(a.id) < 0) ids.push(a.id);
        }
        page.apps = now;
        page.past = page.past.concat([[down, up]]).slice(-page.samples);
        if (ids.length !== page.order.length) page.order = ids;
    }
    onWantedChanged: if (!wanted) { apps = {}; order = []; past = []; asked = false; }      // (the numbers begin with the opening)
    Component.onCompleted: Net.refresh()

    Process {
        id: feed
        running: page.wanted && !pause.running
        command: [Net.client, "watch", "--json"]
        stdout: SplitParser { onRead: line => page.read(line) }
        onExited: if (page.wanted) pause.restart()
    }
    Timer { id: pause; interval: 3000 }

    SetCard {
        title: I18n.tr("Right now")
        T { visible: page.problem !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.amber; text: page.problem }
        T {
            visible: page.problem === "" && page.mode === "gateway"
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.amber
            text: I18n.tr("Behind a gateway VM everything goes through that VM. This page cannot tell the apps apart there.")
        }
        RowLayout {
            visible: page.problem === ""
            Layout.fillWidth: true
            spacing: 24
            readonly property var last: page.past[page.past.length - 1] ?? [0, 0]
            ColumnLayout {
                spacing: 2
                T { text: "↓ " + page.size(parent.parent.last[0]) + "/s"; font.pixelSize: 18 }
                T { text: "↑ " + page.size(parent.parent.last[1]) + "/s"; font.pixelSize: 18; color: Theme.sub }
                Layout.preferredWidth: 170
            }
            // the last two minutes: what came in above the line, what went out below it
            Item {
                id: graph
                Layout.fillWidth: true
                implicitHeight: 64
                clip: true
                readonly property real peak: Math.max(20000, ...page.past.map(p => Math.max(p[0], p[1])))
                Repeater {
                    model: page.samples
                    Item {
                        id: slot
                        required property int index
                        readonly property var v: page.past[page.past.length - page.samples + index] ?? [0, 0]
                        width: Math.max(2, graph.width / page.samples - 2)
                        height: graph.height
                        x: index * graph.width / page.samples
                        Rectangle { width: parent.width; height: Math.round(slot.v[0] / graph.peak * (graph.height / 2 - 1)); y: graph.height / 2 - height; color: Theme.soft }
                        Rectangle { width: parent.width; height: Math.round(slot.v[1] / graph.peak * (graph.height / 2 - 1)); y: graph.height / 2 + 1; color: Theme.dim }
                    }
                }
                Rectangle { width: parent.width; height: 1; y: parent.height / 2; color: Theme.edge }
            }
        }
        Note { text: I18n.tr("This runs only while the page is open, and nothing is written down. The numbers begin with the opening.") }
    }

    T {
        visible: page.asked && page.problem === "" && page.shown.length === 0
        Layout.fillWidth: true
        horizontalAlignment: Text.AlignHCenter
        text: I18n.tr("No app is running.")
        color: Theme.dim
    }

    Repeater {
        model: ScriptModel { values: page.shown }

        Rectangle {
            id: row
            required property string modelData
            readonly property var a: page.apps[modelData] ?? ({ net: "tor", blocked: false, running: false, up: 0, down: 0, up_rate: 0, down_rate: 0, servers: [] })
            readonly property bool all: page.open === modelData
            readonly property var servers: all ? a.servers : a.servers.slice(0, page.few)
            Layout.fillWidth: true
            implicitHeight: inside.implicitHeight + 20
            radius: Theme.radius
            color: Theme.bgAlt
            border { width: 1; color: a.blocked ? Theme.red : Theme.edge }

            ColumnLayout {
                id: inside
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: 10 }
                spacing: 6
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12
                    IconImage { implicitSize: 24; source: Quickshell.iconPath(page.entries[row.modelData]?.icon ?? "", row.modelData === "" ? "privos" : "application-x-executable") }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        T { Layout.fillWidth: true; text: page.nameOf(row.modelData); elide: Text.ElideRight }
                        T {
                            text: row.a.blocked ? I18n.tr("no internet") : row.a.net === "vpn" ? Net.vpnName : "Tor"
                            color: row.a.blocked ? Theme.red : row.a.net === "vpn" ? (Sys.vpn === "" ? Theme.amber : Theme.accent) : Theme.green
                            font.pixelSize: 11
                        }
                    }
                    T { text: "↓ " + page.size(row.a.down_rate) + "/s"; color: row.a.down_rate > 0 ? Theme.text : Theme.dim; font.pixelSize: 12; Layout.preferredWidth: 90; horizontalAlignment: Text.AlignRight }
                    T { text: "↑ " + page.size(row.a.up_rate) + "/s"; color: row.a.up_rate > 0 ? Theme.text : Theme.dim; font.pixelSize: 12; Layout.preferredWidth: 90; horizontalAlignment: Text.AlignRight }
                    Item { visible: row.modelData === ""; Layout.preferredWidth: 110 }
                    GwButton {
                        visible: row.modelData !== ""
                        Layout.preferredWidth: 110
                        label: row.a.blocked ? I18n.tr("Allow") : I18n.tr("Block")
                        tint: row.a.blocked ? Theme.green : Theme.red
                        opacity: Net.busy ? 0.4 : 1
                        onClicked: Net.choose(row.modelData, row.a.blocked ? row.a.net : "none", "")
                    }
                }
                Repeater {
                    model: row.servers.length
                    RowLayout {
                        id: line
                        required property int index
                        readonly property var s: row.servers[index] ?? ({ name: "", ip: "", port: 0, up: 0, down: 0, live: false })
                        Layout.fillWidth: true
                        Layout.leftMargin: 36
                        spacing: 10
                        Rectangle { width: 6; height: 6; radius: Theme.radius; color: line.s.live ? Theme.green : Theme.edge; Layout.alignment: Qt.AlignVCenter }
                        T {
                            Layout.fillWidth: true
                            elide: Text.ElideMiddle
                            font.pixelSize: 12
                            color: line.s.live ? Theme.text : Theme.dim
                            text: (line.s.name || line.s.ip || I18n.tr("unknown server")) + (line.s.port > 0 && line.s.port !== 443 ? ":" + line.s.port : "")
                        }
                        T { text: "↓ " + page.size(line.s.down); color: Theme.dim; font.pixelSize: 11; Layout.preferredWidth: 90; horizontalAlignment: Text.AlignRight }
                        T { text: "↑ " + page.size(line.s.up); color: Theme.dim; font.pixelSize: 11; Layout.preferredWidth: 90; horizontalAlignment: Text.AlignRight }
                        Item { Layout.preferredWidth: 110 }
                    }
                }
                T {
                    visible: row.a.servers.length > page.few
                    Layout.leftMargin: 52
                    text: row.all ? I18n.tr("Show less") : I18n.tr("%1 more").replace("%1", row.a.servers.length - page.few)
                    color: moreArea.containsMouse ? Theme.text : Theme.sub
                    font.pixelSize: 11
                    MouseArea { id: moreArea; anchors.fill: parent; anchors.margins: -4; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: page.open = row.all ? "" : row.modelData }
                }
            }
        }
    }
    T { visible: Net.message !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; text: Net.message; color: Theme.red }
    Note {
        visible: page.shown.length > 0
        text: I18n.tr("The name of a server is known when the app asked for it while this page was open, otherwise its address is shown. What an app sends in its connections cannot be seen here: only where to, and how much.")
    }
}
