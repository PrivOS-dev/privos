import QtQuick
import QtQuick.Layouts
import "vault.js" as V

// What the QR codes on the screen say (VaultCards.qml): a key for 2FA codes goes into the vault, an address can be opened, a Wi-Fi network joined
Rectangle {
    id: card
    required property var cards
    readonly property var found: cards.found
    property var wish: null                    // the 2FA code that is saved as soon as the vault is open
    property var saved: ({})                   // number of the code -> what the vault says about it
    property string said: ""
    property bool saidWell: true

    width: 480
    implicitHeight: col.implicitHeight + 40
    radius: Theme.radius
    color: Theme.bg
    border { width: 1; color: Theme.edge }
    focus: true
    Component.onCompleted: { Vault.watching++; forceActiveFocus(); }
    Component.onDestruction: Vault.watching--
    Keys.onEscapePressed: cards.closeQr()
    Keys.onReturnPressed: event => { if (!event.isAutoRepeat) first(); }
    Keys.onEnterPressed: event => { if (!event.isAutoRepeat) first(); }
    // Enter does what the first button would do; only an address has to be looked at first
    function first() {
        const f = card.found[0];
        if (!f) card.cards.again();
        else if (f.kind === "code" && !card.saved[f.scan]) card.save(f);
        else if (f.kind === "code" && card.saved[f.scan].length === 1) Vault.copy({ code: card.saved[f.scan][0] }, (ok, text) => card.tell(ok, text));
    }

    function tell(ok, text) { card.saidWell = ok; card.said = text; }
    function save(item) {
        card.said = "";
        if (!Vault.open) { card.wish = item; return; }
        card.wish = null;
        Vault.store.request("code_add", { scan: item.scan }, (ok, d) => {
            if (!ok) { card.tell(false, FilesText.error(d)); return; }
            const s = Object.assign({}, card.saved);
            s[item.scan] = d.codes.map(c => c.id);
            card.saved = s;
            Vault.read("codes");
            card.tell(true, d.known === d.codes.length ? I18n.tr("This code was there already.") : I18n.tr("Saved in the vault."));
        });
    }
    Connections { target: Vault; function onOpenChanged() { if (Vault.open && card.wish !== null) { card.save(card.wish); card.forceActiveFocus(); } } }

    MouseArea { anchors.fill: parent }              // clicks on the card do not close it

    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 20 }
        spacing: 16

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            T { text: Theme.glyph(0xF0433); font.pixelSize: 18; color: Theme.sub }
            T { Layout.fillWidth: true; text: card.found.length > 1 ? I18n.tr("%1 QR codes on the screen").arg(card.found.length) : I18n.tr("QR code on the screen"); font { pixelSize: 15; weight: Font.DemiBold } }
            FilesButton { icon: FilesText.iconClose; onClicked: card.cards.closeQr() }
        }

        T {
            visible: card.found.length === 0
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: card.cards.trouble !== "" ? Theme.red : Theme.sub
            text: card.cards.trouble !== "" ? card.cards.trouble : I18n.tr("There is none that can be read. It has to be visible as a whole; make it a little larger (Ctrl and + in the browser) and try again.")
        }

        Repeater {
            model: card.found.slice(0, 5)
            ColumnLayout {
                id: one
                required property var modelData
                required property int index
                readonly property string kind: modelData.kind
                readonly property var ids: kind === "code" ? card.saved[modelData.scan] ?? null : null
                readonly property var codes: ids === null ? [] : Vault.codes.filter(c => ids.indexOf(c.id) >= 0)
                Layout.fillWidth: true
                spacing: 8

                Rectangle { visible: one.index > 0; Layout.fillWidth: true; implicitHeight: 1; color: Theme.line; Layout.bottomMargin: 8 }
                T {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    color: Theme.dim
                    font.pixelSize: 11
                    text: one.kind === "code" ? I18n.tr("Key for 2FA codes") : one.kind === "link" ? I18n.tr("Address") : one.kind === "wifi" ? I18n.tr("Wi-Fi network") : one.kind === "bad" ? I18n.tr("Key for 2FA codes") : I18n.tr("Text")
                }
                T {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    maximumLineCount: 6
                    elide: Text.ElideRight
                    font.pixelSize: one.kind === "text" ? 13 : 15
                    color: one.kind === "bad" ? Theme.red : Theme.text
                    text: one.kind === "code" ? (one.modelData.count > 1 ? I18n.tr("%1 codes from another phone").arg(one.modelData.count) : [one.modelData.issuer, one.modelData.name].filter(x => x !== "").join("  ·  "))
                        : one.kind === "bad" ? FilesText.error({ code: one.modelData.why }) : one.kind === "wifi" ? one.modelData.name : one.modelData.text
                }

                // the code itself, as soon as it is in the vault
                Repeater {
                    model: one.codes.length === 1 ? one.codes : []
                    RowLayout {
                        id: fresh
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 14
                        T { text: V.spaced(fresh.modelData.code); font { pixelSize: 30; letterSpacing: 2 } }
                        CodeTime { code: fresh.modelData }
                        Item { Layout.fillWidth: true }
                        AppsButton { label: I18n.tr("Copy"); kind: "primary"; onClicked: Vault.copy({ code: fresh.modelData.id }, (ok, text) => card.tell(ok, text)) }
                    }
                }
                T { visible: one.codes.length === 1; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; text: I18n.tr("Type this code into the website now: that turns 2FA on. Keep the recovery codes that it shows, too.") }

                RowLayout {
                    visible: one.ids === null && one.kind !== "bad"
                    spacing: 8
                    AppsButton { visible: one.kind === "code"; label: I18n.tr("Save in the vault"); kind: "primary"; enabled: card.wish === null; onClicked: card.save(one.modelData) }
                    AppsButton { visible: one.kind === "link"; label: I18n.tr("Open"); kind: "primary"; onClicked: { Vault.browse(one.modelData.text); card.cards.closeQr(); } }
                    AppsButton { visible: one.kind === "wifi" && Wifi.hardware && Wifi.access; label: I18n.tr("Connect"); kind: "primary"; onClicked: { Wifi.connectTo(one.modelData.name, one.modelData.password, one.modelData.hidden); Session.settingsPage = "network"; Session.settingsOpen = true; card.cards.closeQr(); } }
                    AppsButton { visible: one.kind === "wifi" && one.modelData.password !== ""; label: I18n.tr("Copy the password"); onClicked: Vault.copy({ text: one.modelData.password, secret: true }, (ok, text) => card.tell(ok, text)) }
                    AppsButton { visible: one.kind === "link" || one.kind === "text"; label: I18n.tr("Copy"); onClicked: Vault.copy({ text: one.modelData.text }, (ok, text) => card.tell(ok, text)) }
                }
                T { visible: one.kind === "link"; Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 11; color: Theme.dim; text: I18n.tr("Look at the address first: a QR code can lead anywhere.") }
            }
        }

        VaultAsk {
            id: ask
            visible: card.wish !== null && !Vault.open
            Layout.fillWidth: true
            why: I18n.tr("The vault is locked. Its password, and the code is saved.")
            onVisibleChanged: if (visible) take(); else card.forceActiveFocus()
            onCancelled: card.wish !== null && Vault.store.vaultState !== "none" ? card.wish = null : card.cards.closeQr()
        }

        T { visible: text !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; text: card.said; color: card.saidWell ? Theme.green : Theme.red }
        RowLayout {
            visible: card.found.length === 0
            spacing: 8
            AppsButton { label: I18n.tr("Try again"); kind: "primary"; onClicked: card.cards.again() }
            AppsButton { label: I18n.tr("Close"); onClicked: card.cards.closeQr() }
        }
    }
}
