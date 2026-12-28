import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Widgets

// App by app: its way into the network (Tor, the VPN or none: Net.qml) and whether it asks for a PIN (AppLock.qml). In Settings > Apps and in the
// Gateway desktop.
ColumnLayout {
    id: list
    spacing: 2

    readonly property bool canLock: !Role.priv
    readonly property bool canRoute: Net.access && Net.mode !== "gateway"
    property string pending: ""              // the app that waits for root's password: it wants to use the VPN
    readonly property bool vpnMissing: Sys.vpn === "" && rows.some(r => Net.way(r.id) === "vpn")

    Component.onCompleted: Net.refresh()
    Timer { interval: 5000; repeat: true; running: list.visible; onTriggered: if (!Net.busy) Net.refresh() }

    // what belongs to the shell has no connections of its own
    readonly property var rows: {
        const have = {}, out = [];
        for (const a of DesktopEntries.applications.values) {
            if (a.noDisplay || a.runInTerminal || a.id === "privos-settings" || a.id === "privos-apps") continue;
            have[a.id] = true;
            out.push({ id: a.id, name: a.name, icon: a.icon });
        }
        for (const id in Net.rules) if (!have[id]) out.push({ id: id, name: id, icon: "" });
        return out.sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
    }

    function pick(id, to) {
        Net.message = "";
        if (to === "vpn" && (Net.rules[id]?.net ?? "tor") !== "vpn") { list.pending = id; return; }
        list.pending = "";
        Net.choose(id, to, "");
    }
    function toggleLock(id) {
        if (!AppLock.hasPin) {
            AppLock.wanted = id;
            Session.settingsPage = "privacy";
            Session.settingsOpen = true;
            return;
        }
        const change = () => Prefs.set("lockedApps", AppLock.ids.indexOf(id) >= 0 ? AppLock.ids.filter(x => x !== id) : [...AppLock.ids, id]);
        if (AppLock.ids.indexOf(id) < 0) change(); else AppLock.trust(change);
    }

    Repeater {
        model: ScriptModel { values: list.rows; objectProp: "id" }

        Rectangle {
            id: row
            required property var modelData
            readonly property string app: modelData.id
            readonly property bool asks: list.pending === app
            Layout.fillWidth: true
            implicitHeight: 40 + (asks ? question.implicitHeight + 10 : 0)
            radius: Theme.radius
            color: asks || hover.hovered ? Theme.line : "transparent"
            HoverHandler { id: hover }

            RowLayout {
                id: line
                anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: 8; rightMargin: 8 }
                height: 40
                spacing: 10
                IconImage { implicitSize: 22; source: Quickshell.iconPath(row.modelData.icon, "application-x-executable") }
                T { Layout.fillWidth: true; text: row.modelData.name; elide: Text.ElideRight }
                T { visible: Net.running[row.app] > 0; text: I18n.tr("runs"); color: Theme.dim; font.pixelSize: 11 }
                AppWay {
                    visible: list.canRoute && row.app !== "privos-files"
                    current: row.asks ? "vpn" : Net.way(row.app)
                    vpnOff: Sys.vpn === ""
                    onPicked: value => list.pick(row.app, value)
                }
                // the lock: closed = this app asks for the PIN
                Rectangle {
                    readonly property bool on: AppLock.ids.indexOf(row.app) >= 0
                    visible: list.canLock
                    implicitWidth: 34
                    implicitHeight: 28
                    radius: Theme.radius
                    color: on ? Theme.tint(0.30) : lockArea.containsMouse ? Theme.bg : "transparent"
                    border { width: 1; color: on || lockArea.containsMouse ? Theme.soft : Theme.edge }
                    T { anchors.centerIn: parent; text: parent.on ? Theme.iconLock : Theme.glyph(0xF033F); color: parent.on ? Theme.text : Theme.dim; font.pixelSize: 15 }
                    MouseArea { id: lockArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: list.toggleLock(row.app) }
                }
            }
            ColumnLayout {
                id: question
                visible: row.asks
                anchors { left: parent.left; right: parent.right; top: line.bottom; leftMargin: 40; rightMargin: 8 }
                spacing: 8
                T {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    color: Theme.sub
                    font.pixelSize: 12
                    text: I18n.tr("%1 leaves Tor and uses the VPN: the VPN company can see which servers it talks to. root's password allows it, once for this app.").replace("%1", row.modelData.name)
                }
                RootPassword {
                    ready: !Net.busy
                    label: I18n.tr("Allow")
                    onDone: password => { list.pending = ""; Net.choose(row.app, "vpn", password); }
                    onCancelled: list.pending = ""
                    onVisibleChanged: if (visible) grab()
                }
            }
        }
    }
    T {
        visible: Net.message !== "" || Net.busy
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        text: Net.busy ? I18n.tr("Working ...") : Net.message
        color: Net.busy ? Theme.sub : Theme.red
        font.pixelSize: 12
    }
}
