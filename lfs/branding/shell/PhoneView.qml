import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

// Photos from the phone: the QR code, and what has arrived. The program behind it (branding/share/phone.py) is the door; it runs as long as this is here.
// For the vault it puts every file into memory first; from there the helper of the vault takes it, and only then the phone hears that it has arrived.
Item {
    id: view
    property string area: "open"
    property string path: ""
    property var command: ["privos-share", "--window", "phone"]
    signal closed()

    readonly property bool vault: area === "vault"
    readonly property string stop: (Quickshell.env("XDG_RUNTIME_DIR") ?? "/tmp") + "/privos-phone"
    property string url: ""
    property var rows: []
    property bool here: false                  // the phone has opened the page
    property string kind: ""
    property string why: ""                    // it has ended
    property int came: 0
    property string last: ""                   // the newest file, as it is called now
    property bool wifi: true                   // (or a cable)
    property bool leaving: false               // the window is closed; this stays until the program has tidied up
    property int taking: 0                     // files that are on their way into the vault

    focus: true
    Keys.onEscapePressed: view.leave()

    function begin() {
        url = ""; rows = []; here = false; kind = ""; why = "";
        if (Sharing.phone !== null) { area = Sharing.phone.area; path = Sharing.phone.path; }
        if (vault && !Vault.open) { why = "vault"; return; }
        door.running = true;
        idle.restart();
    }
    function end(reason) {
        if (why === "") why = reason;
        door.stdinEnabled = false;             // (the end of its input: it closes the door, takes away what is not complete, and ends)
        idle.stop();
    }
    function leave() {
        if (leaving) return;
        leaving = true;
        late.restart();
        gone();
    }
    function gone() {
        if (!leaving) return;
        if (!door.running) view.closed();
        else if (taking === 0) end("closed");
    }
    function say(o) { if (door.running && door.stdinEnabled) door.write(JSON.stringify(o) + "\n"); }
    // the vault stays usable for this window while Files is closed
    property bool guest: false
    onVaultChanged: keep()
    function keep() {
        if (vault === guest) return;
        guest = vault;
        if (vault) Vault.store.enter(null); else Vault.store.leave();
    }
    Component.onCompleted: { keep(); begin(); }
    Component.onDestruction: if (guest) Vault.store.leave()
    Connections { target: Vault; enabled: view.vault; function onOpenChanged() { if (!Vault.open) view.end("vault"); } }
    // Files was asked for another folder: a new code, if nothing is on its way
    Connections {
        target: Sharing
        function onPhoneChanged() {
            const to = Sharing.phone;
            if (to === null || (to.area === view.area && to.path === view.path)) return;
            if (view.taking > 0 || view.under()) { Sharing.phone = { area: view.area, path: view.path }; return; }
            if (door.running) view.end("moved"); else view.begin();
        }
    }
    function under() { for (let i = 0; i < files.count; ++i) if (files.get(i).state === "run") return true; return false; }

    Process {
        id: door
        command: view.command.concat(view.vault ? [view.stop, "--fetch"] : [view.path])
        stdinEnabled: true
        stdout: SplitParser { onRead: line => view.read(line) }
        stderr: SplitParser { onRead: line => console.log("phone: " + line) }
        onExited: {
            for (let i = 0; i < files.count; ++i) if (files.get(i).state === "run") files.setProperty(i, "state", "failed");
            stdinEnabled = true;
            if (view.leaving) view.closed();
            else if (view.why === "moved") Qt.callLater(view.begin);
            else if (view.why === "") view.why = "failed";
        }
    }
    Timer { id: idle; interval: 15 * 60000; onTriggered: view.end("idle") }
    Timer { id: late; interval: 30000; onTriggered: view.closed() }

    ListModel { id: files }                    // the newest first: { n, name, size, got, state: "run", "done" or "failed" }
    function at(n) { for (let i = 0; i < files.count; ++i) if (files.get(i).n === n) return i; return -1; }

    function read(line) {
        let e;
        try { e = JSON.parse(line); } catch (x) { return; }
        if (e.event !== "end") idle.restart();
        if (vault) Vault.store.touch();
        const i = e.n !== undefined ? at(e.n) : -1;
        switch (e.event) {
        case "ready": url = e.url; rows = e.rows; wifi = e.wifi; break;
        case "phone": here = true; kind = e.kind; break;
        case "file":
            here = true;
            files.insert(0, { n: e.n, name: e.name, size: e.size, got: 0, state: "run" });
            if (files.count > 2000) files.remove(files.count - 1);
            break;
        case "progress": if (i >= 0) files.setProperty(i, "got", e.got); break;
        case "failed": if (i >= 0) files.setProperty(i, "state", "failed"); break;
        case "done":
            if (vault) take(e);
            else arrived(e.n, e.name, e.path);
            break;
        case "end": if (why === "") why = e.why || "failed"; break;
        }
    }
    function arrived(n, name, to) {
        const i = at(n);
        if (i >= 0) { files.setProperty(i, "name", name); files.setProperty(i, "state", "done"); }
        ++came;
        last = to;
        fresh.restart();
    }
    function take(e) {
        ++taking;
        Vault.store.request("transfer", { items: [{ area: "open", path: e.path }], dest: { area: "vault", path: view.path }, move: true }, (ok, d) => {
            const good = ok && d.names.length === 1 && d.errors.length === 0 && d.skipped.length === 0;
            if (good) arrived(e.n, d.names[0], Vault.store.join(view.path, d.names[0]));
            else { const i = at(e.n); if (i >= 0) files.setProperty(i, "state", "failed"); }
            view.say({ taken: e.n, ok: good });
            --taking;
            gone();
        });
    }
    // the Files window shows this folder: it looks again
    Timer { id: fresh; interval: 700; onTriggered: if (Session.filesOpen && Vault.store.area === view.area && Vault.store.path === view.path && Vault.store.page === "") Vault.store.refresh() }

    ColumnLayout {
        anchors { fill: parent; margins: 24 }
        spacing: 16

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            T { text: Sharing.iconPhone; font.pixelSize: 18; color: Theme.sub }
            T { Layout.fillWidth: true; text: I18n.tr("Photos from the phone"); font.pixelSize: 16; font.weight: Font.DemiBold }
            FilesButton { icon: FilesText.iconClose; onClicked: view.leave() }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 26

            ColumnLayout {
                visible: view.why === ""
                Layout.alignment: Qt.AlignTop
                spacing: 10
                QrPicture { rows: view.rows; most: 280; opacity: view.rows.length > 0 ? 1 : 0.08 }
                T { Layout.preferredWidth: 280; wrapMode: Text.Wrap; font.pixelSize: 11; color: Theme.dim; text: I18n.tr("Only in your own Wi-Fi, and only as long as this window is open.") }
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.alignment: Qt.AlignTop
                spacing: 12

                // it is over
                T { visible: view.why !== "" && view.why !== "moved"; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.amber; text: Sharing.reason(view.why) }
                T { visible: view.why === "no-network"; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; text: I18n.tr("Connect it first. The hotspot of the phone works as well.") }
                AppsButton { visible: view.why !== "" && view.why !== "moved" && view.why !== "gateway" && !door.running && !(view.vault && !Vault.open); label: I18n.tr("New code"); kind: "primary"; onClicked: view.begin() }

                // what to do
                ColumnLayout {
                    visible: view.why === "" && !view.here
                    Layout.fillWidth: true
                    spacing: 12
                    Repeater {
                        model: [view.wifi ? I18n.tr("The phone has to be in the same Wi-Fi as this PC.") : I18n.tr("The phone has to be in the Wi-Fi of the router that this PC is connected to."), I18n.tr("Point its camera at the code and open the page."), I18n.tr("Choose photos, videos or other files there.")]
                        RowLayout {
                            required property var modelData
                            required property int index
                            Layout.fillWidth: true
                            spacing: 12
                            T { text: (parent.index + 1) + "."; color: Theme.sub; Layout.alignment: Qt.AlignTop }
                            T { Layout.fillWidth: true; wrapMode: Text.Wrap; text: parent.modelData }
                        }
                    }
                    T { Layout.fillWidth: true; Layout.topMargin: 6; wrapMode: Text.Wrap; font.pixelSize: 11; color: Theme.dim
                        text: I18n.tr("The page does not open? Guest networks often keep devices apart from each other. Then use the normal Wi-Fi, or the hotspot of the phone.") }
                }

                // what has arrived
                RowLayout {
                    visible: view.here || files.count > 0
                    Layout.fillWidth: true
                    spacing: 8
                    Rectangle { visible: view.why === ""; width: 8; height: 8; radius: 4; color: Theme.green }
                    T {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        color: view.why === "" ? Theme.text : Theme.sub
                        text: files.count > 0 && view.came === 0 ? (view.why === "" ? I18n.tr("The first file is on its way ...") : "")
                                              : files.count > 0 ? (view.came === 1 ? I18n.tr("1 file has arrived.") : I18n.tr("%1 files have arrived.").arg(view.came))
                                              : view.kind !== "" ? I18n.tr("%1 is connected. Choose photos there.").arg(view.kind) : I18n.tr("The phone is connected. Choose photos there.")
                    }
                }
                ListView {
                    id: list
                    visible: files.count > 0
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    model: files
                    delegate: ShareRow {
                        required property var model
                        width: ListView.view.width
                        name: model.name
                        size: model.size
                        got: model.got
                        now: model.state
                    }
                }
                Item { visible: files.count === 0; Layout.fillHeight: true }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            T { text: view.vault ? FilesText.iconLock : FilesText.iconFolder; font.pixelSize: 15; color: view.vault ? Theme.green : Theme.sub }
            T {
                Layout.fillWidth: true
                elide: Text.ElideMiddle
                color: Theme.sub
                text: view.vault ? (view.path === "/" ? I18n.tr("They go into the vault") : I18n.tr("They go into the vault: %1").arg(view.path)) : I18n.tr("They go to %1").arg(view.path.replace(Sharing.home() + "/", "~/"))
            }
            AppsButton { label: I18n.tr("Show in Files"); enabled: view.last !== ""; onClicked: Sharing.show(view.area, view.last) }
        }
    }
}
