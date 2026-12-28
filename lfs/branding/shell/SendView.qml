import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

// Files for a friend, over Tor: the link, and who loads what. The program behind it (branding/share/send.py) hands the files out as long as this is here.
Item {
    id: view
    property var paths: []
    property var command: ["privos-share", "--window", "send"]
    signal closed()

    property var items: []                     // { name, size, dir, files }
    property real size: 0
    property int skipped: 0                       // what cannot be sent (links to other places)
    property string url: ""
    property bool known: false                 // the address is known in the Tor network
    property bool visited: false
    property bool once: false
    property string why: ""                    // it has ended; "once": everything was loaded

    focus: true
    Keys.onEscapePressed: if (view.why !== "") view.closed()
    Component.onCompleted: door.running = true

    Process {
        id: door
        command: view.command.concat(view.paths)
        stdinEnabled: true
        stdout: SplitParser { onRead: line => view.read(line) }
        stderr: SplitParser { onRead: line => console.log("send: " + line) }
        onExited: if (view.why === "") view.why = "failed"
    }

    ListModel { id: loads }                    // the newest first: { n, name, size, got, state }
    function read(line) {
        let e;
        try { e = JSON.parse(line); } catch (x) { return; }
        let i = -1;
        if (e.id !== undefined) for (i = loads.count - 1; i >= 0 && loads.get(i).n !== e.id; --i) {}
        switch (e.event) {
        case "items": items = e.items; size = e.size; skipped = e.left; break;
        case "ready": url = e.url; break;
        case "published": known = true; break;
        case "visit": visited = known = true; break;
        case "load":
            visited = true;
            // (it goes on with one that broke off: the same line)
            for (let k = 0; e.at > 0 && k < loads.count; ++k) if (loads.get(k).name === e.name && loads.get(k).state === "failed") { loads.remove(k); break; }
            loads.insert(0, { n: e.id, name: e.name, size: e.size, got: e.at, state: "run" });
            if (loads.count > 200) loads.remove(loads.count - 1);
            break;
        case "progress": if (i >= 0) loads.setProperty(i, "got", e.at); break;
        case "loaded": if (i >= 0) loads.setProperty(i, "state", "done"); break;
        case "part": if (i >= 0) loads.remove(i); break;
        case "changed": if (i >= 0) loads.setProperty(i, "state", "changed"); break;
        case "broken": if (i >= 0 && loads.get(i).state === "run") loads.setProperty(i, "state", "failed"); break;
        case "end": why = e.why || "failed"; break;
        }
    }

    ColumnLayout {
        anchors { fill: parent; margins: 24 }
        spacing: 14

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            T { text: Sharing.iconSend; font.pixelSize: 18; color: Theme.sub }
            T { Layout.fillWidth: true; text: I18n.tr("Send over Tor"); font.pixelSize: 16; font.weight: Font.DemiBold }
            FilesButton { icon: FilesText.iconClose; onClicked: view.closed() }
        }

        // what it is about
        RowLayout {
            visible: view.items.length > 0
            Layout.fillWidth: true
            spacing: 12
            T {
                Layout.fillWidth: true
                elide: Text.ElideRight
                text: view.items.slice(0, 3).map(i => i.dir ? i.name + "/" : i.name).join(", ") + (view.items.length > 3 ? "  " + I18n.tr("and %1 more").arg(view.items.length - 3) : "")
            }
            T { text: FilesText.size(view.size); color: Theme.sub }
        }
        T { visible: view.skipped > 0; Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 11; color: Theme.dim
            text: I18n.tr("%1 item(s) are left out: links to other places, or files that cannot be read.").arg(view.skipped) }

        // the link
        Rectangle {
            visible: view.why === ""
            Layout.fillWidth: true
            implicitHeight: 44
            color: Theme.bgAlt
            border { width: 1; color: view.known ? Theme.edge : Theme.line }
            RowLayout {
                anchors { fill: parent; leftMargin: 14; rightMargin: 7 }
                spacing: 10
                TextInput {
                    id: link
                    Layout.fillWidth: true
                    readOnly: true
                    selectByMouse: true
                    clip: true
                    text: view.url
                    onTextChanged: cursorPosition = 0        // (its beginning is what is seen)
                    color: view.known ? Theme.text : Theme.dim
                    selectionColor: Theme.tint(0.35)
                    selectedTextColor: Theme.text
                    font { family: Theme.font; pixelSize: 11 }
                }
                AppsButton {
                    label: said.running ? I18n.tr("Copied") : I18n.tr("Copy")
                    kind: "primary"
                    enabled: view.url !== ""
                    onClicked: { Quickshell.execDetached(["wl-copy", "--", view.url]); said.restart(); }
                    Timer { id: said; interval: 1600 }
                }
            }
        }
        RowLayout {
            visible: view.why === ""
            Layout.fillWidth: true
            spacing: 8
            Rectangle { width: 8; height: 8; radius: 4; color: view.known ? Theme.green : Theme.amber; Layout.alignment: Qt.AlignTop; Layout.topMargin: 5 }
            T {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: view.url === "" ? I18n.tr("Tor makes an address ...") : !view.known ? I18n.tr("Tor makes the address known. That takes up to a minute.")
                    : view.visited ? I18n.tr("Somebody has opened the link.") : I18n.tr("The link works. Send it to your friend: it opens in Tor Browser.")
            }
        }
        T { visible: view.why === ""; Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 11; color: Theme.dim
            text: I18n.tr("The files come straight from this PC, through Tor. It has to stay on, and this window open. Everybody who has the link can load them, so send it in a chat that nobody else reads.") }
        RowLayout {
            visible: view.why === ""
            Layout.fillWidth: true
            spacing: 12
            SetSwitch { checked: view.once; onToggled: v => { view.once = v; door.write(JSON.stringify({ once: v }) + "\n"); } }
            T { Layout.fillWidth: true; wrapMode: Text.Wrap; text: I18n.tr("End the link when everything was loaded once") }
        }

        // it is over
        T { visible: view.why !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; color: view.why === "once" ? Theme.green : Theme.amber
            text: view.why === "once" ? I18n.tr("Everything was loaded. The link does not work any more.") : Sharing.reason(view.why) }

        ListView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            model: loads
            delegate: ShareRow {
                required property var model
                width: ListView.view.width
                name: model.name
                size: model.size
                got: model.got
                now: model.state
                failed: model.state === "changed" ? I18n.tr("the file has changed: make a new link") : I18n.tr("broke off")
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            AppsButton { label: view.why !== "" ? I18n.tr("Close") : I18n.tr("Stop sending"); onClicked: view.closed() }
        }
    }
}
