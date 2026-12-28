import QtQuick
import QtQuick.Layouts
import "vault.js" as V

// The page "2FA codes" of the vault: every code with the time that is left. A click copies it.
Item {
    id: pg
    required property FilesStore store
    readonly property var rows: V.find(Vault.codes, pg.store.query, ["issuer", "name"])
    property string chosen: ""
    readonly property var row: rows.find(r => r.id === chosen) ?? null
    readonly property bool typing: add.visible || name.visible || gone.visible || picture.visible
    signal rest()

    Component.onCompleted: Vault.watching++
    Component.onDestruction: Vault.watching--

    function copy(id) { chosen = id; Vault.copy({ code: id }); rest(); }
    function press(event) {
        const i = rows.findIndex(r => r.id === chosen);
        if (event.key === Qt.Key_Down && rows.length > 0) chosen = rows[Math.min(rows.length - 1, i + 1)].id;
        else if (event.key === Qt.Key_Up && rows.length > 0) chosen = rows[Math.max(0, i - 1)].id;
        else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter || (event.key === Qt.Key_C && event.modifiers === Qt.ControlModifier)) && row !== null) copy(row.id);
        else if (event.key === Qt.Key_N && event.modifiers === Qt.ControlModifier) add.ask();
        else if (event.key === Qt.Key_F2 && row !== null) name.ask();
        else if (event.key === Qt.Key_Delete && row !== null) gone.open();
        else return false;
        return true;
    }
    function draw() { pg.store.request("code_qr", { code: pg.chosen }, (ok, d) => { if (!ok) { pg.store.notify(FilesText.error(d), "bad"); return; } picture.rows = d.rows; picture.open(); }); }

    RowLayout {
        id: tools
        anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: 12; rightMargin: 14 }
        height: 39
        spacing: 2
        FilesButton { icon: Theme.glyph(0xF0433); label: I18n.tr("Read from the screen"); onClicked: Vault.scan() }
        FilesButton { icon: FilesText.iconKey; label: I18n.tr("Type a key"); onClicked: add.ask() }
        Item { Layout.fillWidth: true }
        T { visible: tools.width > 560; text: I18n.tr("A click copies the code"); color: Theme.dim; font.pixelSize: 11 }
    }
    Rectangle { anchors { left: parent.left; right: parent.right; top: tools.bottom; leftMargin: 14; rightMargin: 14 } height: 1; color: Theme.line }

    ColumnLayout {
        visible: Vault.codes.length === 0 && (Vault.have.codes === true || Vault.bad !== "")
        anchors { horizontalCenter: parent.horizontalCenter; verticalCenter: parent.verticalCenter; verticalCenterOffset: -10 }
        width: Math.min(parent.width - 60, 440)
        spacing: 14
        T { Layout.alignment: Qt.AlignHCenter; text: Theme.glyph(0xF0433); font.pixelSize: 34; color: Theme.sub }
        T {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            color: Vault.bad !== "" ? Theme.red : Theme.sub
            text: Vault.bad !== "" ? Vault.bad : I18n.tr("No codes yet. Turn on 2FA at a website: it shows a QR code for the app on a phone. Leave it on the screen and press the button (or Super+C). No phone is needed.")
        }
        RowLayout {
            visible: Vault.bad === ""
            Layout.alignment: Qt.AlignHCenter
            spacing: 8
            AppsButton { label: I18n.tr("Read from the screen"); kind: "primary"; onClicked: Vault.scan() }
            AppsButton { label: I18n.tr("Type a key"); onClicked: add.ask() }
        }
    }

    ListView {
        id: list
        visible: Vault.codes.length > 0
        anchors { left: parent.left; right: parent.right; top: tools.bottom; bottom: foot.top; margins: 6; topMargin: 7 }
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
            readonly property bool on: modelData.id === pg.chosen
            width: ListView.view.width
            height: 54
            color: on ? Theme.tint(0.26) : hit.containsMouse ? Theme.line : "transparent"
            MouseArea { id: hit; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: pg.copy(line.modelData.id) }
            RowLayout {
                anchors { fill: parent; leftMargin: 14; rightMargin: 14 }
                spacing: 12
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    T { Layout.fillWidth: true; text: line.modelData.issuer || line.modelData.name; elide: Text.ElideRight; font.weight: Font.DemiBold }
                    T { visible: line.modelData.issuer !== "" && line.modelData.name !== ""; Layout.fillWidth: true; text: line.modelData.name; color: Theme.dim; font.pixelSize: 11; elide: Text.ElideRight }
                }
                RowLayout {
                    visible: line.on
                    spacing: 0
                    FilesButton { icon: Theme.glyph(0xF0432); onClicked: pg.draw() }
                    FilesButton { icon: FilesText.iconRename; onClicked: name.ask() }
                    FilesButton { icon: FilesText.iconDelete; kind: "danger"; onClicked: gone.open() }
                }
                T { text: V.spaced(line.modelData.code); font { pixelSize: 22; letterSpacing: 1 } color: line.modelData.until <= Vault.now ? Theme.dim : Theme.text }
                CodeTime { code: line.modelData }
            }
        }
        T { visible: pg.rows.length === 0; anchors.centerIn: parent; text: I18n.tr("Nothing found."); color: Theme.dim }
    }
    T {
        id: foot
        visible: list.visible
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 14; bottomMargin: 8 }
        text: I18n.tr("If a website refuses every code, the clock of this computer is wrong. Keep the recovery codes of the website somewhere else, too.")
        wrapMode: Text.Wrap
        color: Theme.dim
        font.pixelSize: 11
    }

    component Field: GwField { Layout.fillWidth: true; focusColor: Theme.accent; input.activeFocusOnTab: true }
    Sheet {
        id: add
        function ask() { issuer.text = ""; account.text = ""; key.text = ""; open(); issuer.input.forceActiveFocus(); }
        anchors.fill: parent
        title: I18n.tr("Type a key")
        text: I18n.tr("Next to the QR code most websites show a key made of letters and digits (often called “setup key”). Gaps in it do not matter.")
        ok: I18n.tr("Save")
        onAccepted: pg.store.request("code_add", { text: key.text, issuer: issuer.text, name: account.text }, (ok, d) => {
            if (!ok) { error = FilesText.error(d); return; }
            pg.chosen = d.codes[0].id;
            Vault.read("codes");
            close();
            if (d.known > 0) pg.store.notify(I18n.tr("This code was there already."), "");
        })
        onClosed: { key.text = ""; pg.rest(); }
        Field { id: issuer; placeholder: I18n.tr("Website or service"); onAccepted: account.input.forceActiveFocus(); onCancelled: add.close() }
        Field { id: account; placeholder: I18n.tr("Name of the account"); onAccepted: key.input.forceActiveFocus(); onCancelled: add.close() }
        Field { id: key; placeholder: I18n.tr("Key"); onAccepted: add.accepted(); onCancelled: add.close() }
    }
    Sheet {
        id: name
        function ask() { newIssuer.text = pg.row.issuer; newName.text = pg.row.name; open(); newIssuer.input.forceActiveFocus(); newIssuer.input.selectAll(); }
        anchors.fill: parent
        title: I18n.tr("Rename")
        ok: I18n.tr("Save")
        onAccepted: pg.store.request("code_rename", { code: pg.chosen, issuer: newIssuer.text, name: newName.text }, (ok, d) => { if (!ok) { error = FilesText.error(d); return; } Vault.read("codes"); close(); })
        onClosed: pg.rest()
        Field { id: newIssuer; placeholder: I18n.tr("Website or service"); onAccepted: newName.input.forceActiveFocus(); onCancelled: name.close() }
        Field { id: newName; placeholder: I18n.tr("Name of the account"); onAccepted: name.accepted(); onCancelled: name.close() }
    }
    Sheet {
        id: gone
        anchors.fill: parent
        title: I18n.tr("Delete “%1”?").arg(pg.row ? pg.row.issuer || pg.row.name : "")
        text: I18n.tr("Turn off 2FA at the website first. Without this code you cannot sign in there any more, and nobody can bring it back.")
        ok: I18n.tr("Delete")
        danger: true
        onAccepted: { const id = pg.chosen; close(); pg.store.request("code_delete", { code: id }, (ok, d) => { if (!ok) pg.store.notify(FilesText.error(d), "bad"); pg.chosen = ""; Vault.read("codes"); }); }
        onClosed: pg.rest()
    }
    Sheet {
        id: picture
        property var rows: []
        anchors.fill: parent
        cardWidth: 380
        title: pg.row ? pg.row.issuer || pg.row.name : ""
        text: I18n.tr("Scan it with the 2FA app of a phone: then the phone shows the same codes. Whoever takes a picture of it can make them, too.")
        onClosed: { rows = []; pg.rest(); }
        QrPicture { rows: picture.rows; Layout.alignment: Qt.AlignHCenter }
    }
}
