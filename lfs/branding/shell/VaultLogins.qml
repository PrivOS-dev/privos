import QtQuick
import QtQuick.Layouts
import "vault.js" as V

// The page "Passwords" of the vault: the logins on the left, the one that is chosen on the right
Item {
    id: pg
    required property FilesStore store
    readonly property var rows: V.find(Vault.logins, pg.store.query, ["title", "user", "url"])
    property string chosen: ""
    readonly property var row: rows.find(r => r.id === chosen) ?? null
    property string mode: ""                   // "": the login is shown; "new" or "edit": the form
    readonly property bool typing: mode !== "" || gone.visible || taken.visible
    signal rest()                              // the keys belong to the window again

    function choose(id) { if (mode === "") { chosen = id; rest(); } }
    function begin(what) { mode = what; }
    function done(id) { mode = ""; if (id !== "") { chosen = id; Vault.read("logins"); } rest(); }
    // a key that no text field wanted: true if it means something here
    function press(event) {
        const i = rows.findIndex(r => r.id === chosen);
        if (event.key === Qt.Key_Down && rows.length > 0) choose(rows[Math.min(rows.length - 1, i + 1)].id);
        else if (event.key === Qt.Key_Up && rows.length > 0) choose(rows[Math.max(0, i - 1)].id);
        else if (event.key === Qt.Key_N && event.modifiers === Qt.ControlModifier) begin("new");
        else if (event.key === Qt.Key_C && event.modifiers === Qt.ControlModifier && row !== null) Vault.copy({ login: row.id, what: "password" });
        else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && row !== null) begin("edit");
        else if (event.key === Qt.Key_Delete && row !== null) gone.open();
        else return false;
        return true;
    }
    function bring() {
        Vault.choose(JSON.stringify({ kind: "open", title: I18n.tr("The list of passwords (a CSV file)"), accept_label: I18n.tr("Import"), filters: [["CSV", [[0, "*.csv"], [0, "*.txt"]]]] }), path => {
            pg.store.request("login_import", { path: path }, (ok, d) => {
                if (!ok) { pg.store.notify(FilesText.error(d), "bad"); return; }
                Vault.read("logins");
                taken.path = path;
                taken.text = I18n.tr("%1 new, %2 were there already, %3 could not be read.").arg(d.added).arg(d.known).arg(d.bad) + "\n\n"
                    + I18n.tr("The file itself is not encrypted: everybody who gets it can read all the passwords in it. Delete it when everything is here.");
                taken.open();
            });
        });
    }

    RowLayout {
        id: tools
        anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: 12; rightMargin: 14 }
        height: 39
        spacing: 2
        FilesButton { icon: Theme.glyph(0xF0415); label: I18n.tr("New login"); enabled: pg.mode === ""; onClicked: pg.begin("new") }
        FilesButton { icon: Theme.glyph(0xF02FA); label: I18n.tr("Import"); enabled: pg.mode === ""; onClicked: pg.bring() }
        Item { Layout.fillWidth: true }
        T { visible: tools.width > 560; text: I18n.tr("Super+P types a login into the window in front"); color: Theme.dim; font.pixelSize: 11 }
    }
    Rectangle { anchors { left: parent.left; right: parent.right; top: tools.bottom; leftMargin: 14; rightMargin: 14 } height: 1; color: Theme.line }

    // nothing there yet
    ColumnLayout {
        visible: Vault.logins.length === 0 && pg.mode === "" && (Vault.have.logins === true || Vault.bad !== "")
        anchors { horizontalCenter: parent.horizontalCenter; verticalCenter: parent.verticalCenter; verticalCenterOffset: -10 }
        width: Math.min(parent.width - 60, 420)
        spacing: 14
        T { Layout.alignment: Qt.AlignHCenter; text: FilesText.iconKey; font.pixelSize: 34; color: Theme.sub }
        T {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            color: Vault.bad !== "" ? Theme.red : Theme.sub
            text: Vault.bad !== "" ? Vault.bad : I18n.tr("There are no passwords yet. Make the first one, or bring the list of your browser or of another password manager (exported as CSV).")
        }
        RowLayout {
            visible: Vault.bad === ""
            Layout.alignment: Qt.AlignHCenter
            spacing: 8
            AppsButton { label: I18n.tr("New login"); kind: "primary"; onClicked: pg.begin("new") }
            AppsButton { label: I18n.tr("Import"); onClicked: pg.bring() }
        }
    }

    ListView {
        id: list
        visible: Vault.logins.length > 0
        anchors { left: parent.left; top: tools.bottom; bottom: parent.bottom; margins: 6; topMargin: 7 }
        width: Math.max(210, Math.min(340, pg.width * 0.42))
        clip: true
        model: pg.rows
        spacing: 1
        boundsBehavior: Flickable.StopAtBounds
        onContentYChanged: pg.store.touch()
        currentIndex: pg.rows.findIndex(r => r.id === pg.chosen)
        onCurrentIndexChanged: if (currentIndex >= 0) positionViewAtIndex(currentIndex, ListView.Contain)
        delegate: Rectangle {
            id: line
            required property var modelData
            width: ListView.view.width
            height: 46
            color: modelData.id === pg.chosen ? Theme.tint(0.26) : hit.containsMouse ? Theme.line : "transparent"
            RowLayout {
                anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                spacing: 10
                Rectangle {
                    implicitWidth: 26
                    implicitHeight: 26
                    color: Theme.bgAlt
                    border { width: 1; color: Theme.edge }
                    T { anchors.centerIn: parent; text: line.modelData.title.charAt(0).toUpperCase(); color: Theme.sub; font.weight: Font.DemiBold }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    T { Layout.fillWidth: true; text: line.modelData.title; elide: Text.ElideRight }
                    T { visible: text !== ""; Layout.fillWidth: true; text: line.modelData.user; color: Theme.dim; font.pixelSize: 11; elide: Text.ElideRight }
                }
                T { visible: line.modelData.same || line.modelData.short; text: line.modelData.same ? I18n.tr("twice") : I18n.tr("short"); color: Theme.amber; font.pixelSize: 10 }
                T { visible: line.modelData.code; text: "2FA"; color: Theme.dim; font.pixelSize: 10 }
            }
            MouseArea { id: hit; anchors.fill: parent; hoverEnabled: true; onClicked: pg.choose(line.modelData.id); onDoubleClicked: Vault.copy({ login: line.modelData.id, what: "password" }) }
        }
        T { visible: pg.rows.length === 0; anchors.centerIn: parent; text: I18n.tr("Nothing found."); color: Theme.dim }
    }

    Rectangle {
        visible: list.visible || pg.mode !== ""
        anchors { left: list.visible ? list.right : parent.left; right: parent.right; top: tools.bottom; topMargin: 1; bottom: parent.bottom; leftMargin: list.visible ? 6 : 0 }
        color: Theme.bgAlt
        Rectangle { visible: list.visible; anchors { left: parent.left; top: parent.top; bottom: parent.bottom } width: 1; color: Theme.line }
        VaultLogin {
            visible: pg.mode === "" && pg.row !== null
            anchors.fill: parent
            row: pg.row
            onEdit: pg.begin("edit")
            onRemove: gone.open()
        }
        T {
            visible: pg.mode === "" && pg.row === null
            anchors.centerIn: parent
            width: parent.width - 40
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            color: Theme.dim
            text: {
                const twice = Vault.logins.filter(l => l.same).length, few = Vault.logins.filter(l => l.short).length;
                return [I18n.tr("Choose a login. A double click copies its password."), twice > 0 ? I18n.tr("%1 logins share a password with another one.").arg(twice) : "",
                        few > 0 ? I18n.tr("%1 passwords are short.").arg(few) : ""].filter(x => x !== "").join("\n\n");
            }
        }
        Loader {
            anchors.fill: parent
            active: pg.mode !== ""
            sourceComponent: VaultLoginEdit {
                login: pg.mode === "edit" && pg.row !== null ? pg.row.id : ""
                onSaved: id => pg.done(id)
                onCancelled: pg.done("")
            }
        }
    }

    Sheet {
        id: gone
        anchors.fill: parent
        title: I18n.tr("Delete “%1”?").arg(pg.row?.title ?? "")
        text: I18n.tr("The name, the password and the note are gone for good. The account at the website stays as it is.")
        ok: I18n.tr("Delete")
        danger: true
        onAccepted: {
            const id = pg.chosen;
            close();
            pg.store.request("login_delete", { login: id }, (ok, d) => { if (!ok) pg.store.notify(FilesText.error(d), "bad"); pg.chosen = ""; Vault.read("logins"); });
        }
        onClosed: pg.rest()
    }
    Sheet {
        id: taken
        property string path: ""
        anchors.fill: parent
        title: I18n.tr("The passwords are in the vault")
        ok: I18n.tr("Delete the file")
        cancel: I18n.tr("Keep it")
        danger: true
        onAccepted: {
            const file = path;
            close();
            pg.store.request("delete", { area: "open", paths: [file] }, (ok, d) => {
                const good = ok && d.errors.length === 0;
                pg.store.notify(good ? I18n.tr("The file is deleted.") : FilesText.error(ok ? d.errors[0] : d), good ? "good" : "bad");
            });
        }
        onClosed: pg.rest()
    }
}
