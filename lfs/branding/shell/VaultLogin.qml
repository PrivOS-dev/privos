import QtQuick
import QtQuick.Layouts
import "vault.js" as V

// One login: its fields with small buttons to copy them. The password comes from the helper only when the eye is pressed.
Item {
    id: v
    required property var row                  // the line of the list
    property var d: null                       // what the helper says about it
    property bool plain: false                 // with the password
    property bool past: false                  // the earlier passwords are shown
    readonly property var code: d !== null && d.code_id !== "" ? Vault.codeOf(d.code_id) : null
    signal edit()
    signal remove()

    readonly property string mark: row === null ? "" : row.id + " " + row.changed + " " + row.title + row.user + row.url + row.note + row.code
    onMarkChanged: { d = null; plain = false; past = false; ask(false); }
    onVisibleChanged: if (visible) { plain = false; past = false; ask(false); }          // (back from the form)
    Component.onCompleted: ask(false)
    function ask(withPassword) {
        if (v.row === null) return;
        const id = v.row.id;
        Vault.store.request("login", { login: id, plain: withPassword }, (ok, r) => {
            if (v.row === null || v.row.id !== id) return;
            if (!ok) { Vault.store.notify(FilesText.error(r), "bad"); return; }
            v.plain = withPassword;
            v.d = r;
        });
    }
    function copy(what) { if (v.row !== null) Vault.copy({ login: v.row.id, what: what }); }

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
            spacing: 12
            visible: v.d !== null

            T { Layout.fillWidth: true; text: v.d?.title ?? ""; font { pixelSize: 17; weight: Font.DemiBold } wrapMode: Text.Wrap }

            VaultField {
                visible: value !== ""
                label: I18n.tr("Name")
                value: v.d?.user ?? ""
                FilesButton { icon: FilesText.iconCopy; onClicked: v.copy("user") }
            }
            VaultField {
                visible: v.d?.has ?? false
                label: I18n.tr("Password")
                value: v.plain ? v.d?.password ?? "" : "••••••••••••"
                lines: v.plain
                FilesButton { icon: v.plain ? FilesText.iconEyeOff : FilesText.iconEye; on: v.plain; onClicked: v.ask(!v.plain) }
                FilesButton { icon: FilesText.iconCopy; onClicked: v.copy("password") }
            }
            T { visible: v.row?.same ?? false; Layout.fillWidth: true; text: I18n.tr("Another login has the same password. If one of the websites is broken into, the other one is open, too."); color: Theme.amber; font.pixelSize: 11; wrapMode: Text.Wrap }
            T { visible: v.row?.short ?? false; Layout.fillWidth: true; text: I18n.tr("This password is short. Edit, and the dice make a better one."); color: Theme.amber; font.pixelSize: 11; wrapMode: Text.Wrap }
            VaultField {
                visible: v.code !== null
                label: I18n.tr("2FA code")
                value: v.code !== null ? V.spaced(v.code.code) : ""
                CodeTime { code: v.code; Layout.alignment: Qt.AlignVCenter }
                FilesButton { icon: FilesText.iconCopy; onClicked: v.copy("code") }
            }
            VaultField {
                visible: value !== ""
                label: I18n.tr("Website")
                value: v.d?.url ?? ""
                FilesButton { visible: V.web(v.d?.url ?? "") !== ""; icon: FilesText.iconOpen; onClicked: Vault.browse(v.d.url) }
                FilesButton { icon: FilesText.iconCopy; onClicked: Vault.copy({ text: v.d.url }) }
            }
            VaultField {
                visible: value !== ""
                label: I18n.tr("Note")
                value: v.d?.note ?? ""
                lines: true
            }

            T {
                Layout.fillWidth: true
                text: v.d === null ? "" : new Date(v.d.changed * 1000).toDateString() === new Date().toDateString() ? I18n.tr("The password is from today.") : I18n.tr("The password is from %1.").arg(FilesText.date(v.d.changed))
                visible: v.d?.has ?? false
                color: Theme.dim
                font.pixelSize: 11
            }
            FilesButton {
                visible: v.d !== null && v.d.old.length > 0
                Layout.leftMargin: -9
                label: I18n.tr("Earlier passwords: %1").arg(v.d?.old.length ?? 0)
                on: v.past
                onClicked: { v.past = !v.past; if (v.past && !v.plain) v.ask(true); }
            }
            Repeater {
                model: v.past && v.plain ? v.d?.old ?? [] : []
                VaultField {
                    id: before
                    required property var modelData
                    label: I18n.tr("until %1").arg(FilesText.date(modelData.until))
                    value: modelData.password
                    lines: true
                    FilesButton { icon: FilesText.iconCopy; onClicked: Vault.copy({ text: before.modelData.password, secret: true }) }
                }
            }

            RowLayout {
                spacing: 8
                AppsButton { label: I18n.tr("Edit"); onClicked: v.edit() }
                AppsButton { label: I18n.tr("Delete"); kind: "danger"; onClicked: v.remove() }
            }
        }
    }
}
