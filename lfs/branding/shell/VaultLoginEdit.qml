import QtQuick
import QtQuick.Layouts
import "vault.js" as V

// The form for a login, a new one or one that changes. The dice make a password.
Item {
    id: e
    property string login: ""                  // its id; "" = a new one
    property bool ready: login === ""          // a login that changes is read first, with its password
    property bool dice: false
    property bool reveal: false
    property string code: ""
    property string error: ""
    signal saved(string id)
    signal cancelled()

    Component.onCompleted: {
        if (login === "") { title.input.forceActiveFocus(); return; }
        Vault.store.request("login", { login: login, plain: true }, (ok, d) => {
            if (!ok) { Vault.store.notify(FilesText.error(d), "bad"); e.cancelled(); return; }
            title.text = d.title; user.text = d.user; password.text = d.password; url.text = d.url; note.text = d.note; e.code = d.code;
            e.ready = true;
            title.input.forceActiveFocus();
        });
    }
    function roll() {
        Vault.store.request("password", { length: Math.round(long.shown), symbols: signs.checked }, (ok, d) => { if (ok) { password.text = d.password; e.reveal = true; } });
    }
    function save() {
        if (!e.ready) return;
        const l = { title: title.text, user: user.text, password: password.text, url: url.text, note: note.text, code: e.code };
        if (e.login !== "") l.id = e.login;
        Vault.store.request("login_save", { login: l }, (ok, d) => { if (ok) e.saved(d.id); else e.error = FilesText.error(d); });
    }
    Keys.onEscapePressed: cancelled()
    Keys.onPressed: event => { if (event.key === Qt.Key_S && event.modifiers === Qt.ControlModifier) { event.accepted = true; save(); } }

    component Label: T { color: Theme.dim; font.pixelSize: 11; Layout.topMargin: 6 }
    component Field: GwField {
        Layout.fillWidth: true
        focusColor: Theme.accent
        input.activeFocusOnTab: true
        onAccepted: e.save()
        onCancelled: e.cancelled()
    }

    Flickable {
        id: fl
        anchors { fill: parent; margins: 18; bottomMargin: 0 }
        contentWidth: width
        contentHeight: col.implicitHeight + 18
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: col
            width: fl.width
            spacing: 4
            enabled: e.ready

            T { text: e.login === "" ? I18n.tr("New login") : I18n.tr("Edit the login"); font { pixelSize: 17; weight: Font.DemiBold } Layout.bottomMargin: 4 }

            Label { text: I18n.tr("What it is for") }
            Field { id: title; placeholder: I18n.tr("for example the name of the website") }
            Label { text: I18n.tr("Name or e-mail address") }
            Field { id: user }
            Label { text: I18n.tr("Password") }
            RowLayout {
                Layout.fillWidth: true
                spacing: 4
                Field { id: password; secret: !e.reveal }
                FilesButton { icon: e.reveal ? FilesText.iconEyeOff : FilesText.iconEye; on: e.reveal; onClicked: e.reveal = !e.reveal }
                FilesButton { icon: Theme.glyph(0xF076E); on: e.dice; onClicked: { e.dice = !e.dice; if (e.dice) e.roll(); } }
            }
            ColumnLayout {
                visible: e.dice
                Layout.fillWidth: true
                Layout.topMargin: 4
                Layout.bottomMargin: 4
                spacing: 6
                RowLayout {
                    Layout.fillWidth: true
                    T { text: I18n.tr("Length"); color: Theme.sub; Layout.fillWidth: true }
                    SetSlider { id: long; from: 8; to: 64; step: 1; value: 20; trackWidth: 130; onReleased: value => { long.value = value; e.roll(); } }
                }
                RowLayout {
                    Layout.fillWidth: true
                    T { text: I18n.tr("With signs like ! and #"); color: Theme.sub; Layout.fillWidth: true }
                    SetSwitch { id: signs; checked: true; onToggled: value => { signs.checked = value; e.roll(); } }
                }
                FilesButton { Layout.leftMargin: -9; icon: Theme.glyph(0xF0450); label: I18n.tr("Another one"); onClicked: e.roll() }
            }
            Label { text: I18n.tr("Website") }
            Field { id: url; placeholder: "example.org" }
            Label { text: I18n.tr("2FA code") }
            SetDropdown {
                minWidth: Math.min(260, fl.width)
                options: [{ value: "", label: I18n.tr("The one of the same name") }, { value: "-", label: I18n.tr("None") }]
                    .concat(Vault.codes.map(c => ({ value: c.id, label: [c.issuer, c.name].filter(x => x !== "").join(", ") })))
                current: e.code
                onPicked: value => e.code = value
            }
            Label { text: I18n.tr("Note") }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: Math.max(64, note.implicitHeight + 16)
                radius: Theme.radius
                color: Theme.bg
                border { width: 1; color: note.activeFocus ? Theme.accent : Theme.line }
                TextEdit {
                    id: note
                    anchors { fill: parent; margins: 8; leftMargin: 10; rightMargin: 10 }
                    color: Theme.text
                    font { family: Theme.font; pixelSize: Theme.fontSize }
                    selectionColor: Theme.accent
                    selectedTextColor: Theme.bg
                    selectByMouse: true
                    textFormat: TextEdit.PlainText
                    wrapMode: TextEdit.Wrap
                    activeFocusOnTab: true
                }
            }

            T { visible: text !== ""; Layout.fillWidth: true; Layout.topMargin: 6; text: e.error; color: Theme.red; wrapMode: Text.Wrap }
            RowLayout {
                Layout.topMargin: 10
                spacing: 8
                AppsButton { label: I18n.tr("Save"); kind: "primary"; onClicked: e.save() }
                AppsButton { label: I18n.tr("Cancel"); onClicked: e.cancelled() }
            }
        }
    }
}
