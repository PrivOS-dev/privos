import QtQuick
import QtQuick.Layouts
import "vault.js" as V

// The card that types a login into the window in front (VaultCards.qml): the logins that fit the window come first. The keyboard does everything:
// letters search, the arrows choose, Tab changes what is typed, Enter types it. It acts when the key comes UP again: a key that is still held
// down would mix with the ones that are typed.
Rectangle {
    id: card
    required property var cards
    readonly property var win: cards.win
    readonly property var rows: V.rank(Vault.logins, win, box.text, Vault.used, Vault.recent)
    property int at: -1
    property bool picked: false                // somebody chose the row
    readonly property var row: rows[at] ?? null
    readonly property string usual: win === null || V.isTerminal(win) ? "password" : "both"
    property string what: usual
    property bool turned: false                // somebody chose what is typed
    readonly property var kinds: V.kinds(row).filter(k => win !== null || k !== "both")       // (two things do not fit into the clipboard)
    readonly property string kind: kinds.indexOf(what) >= 0 ? what : kinds[0] ?? ""
    property var armed: null                   // Enter is down: { enter: press Enter afterwards, too }
    property var held: []

    width: 540
    implicitHeight: col.implicitHeight + 36
    radius: Theme.radius
    color: Theme.bg
    border { width: 1; color: Theme.edge }

    Component.onCompleted: { if (Vault.open) Vault.read("logins"); start(); }
    Connections { target: Vault; function onOpenChanged() { if (Vault.open) { Vault.read("logins"); card.start(); } } }
    function start() { if (Vault.open) box.forceActiveFocus(); else ask.take(); }

    // which row is chosen by itself: none when nothing fits the window (Enter must not type the first one that comes along)
    onRowsChanged: if (!picked) first()
    function first() {
        const t = Vault.typed, next = rows.findIndex(r => r.id === t.id);
        const code = box.text === "" && win !== null && win.address === t.win && next >= 0 && rows[next].code && Date.now() - t.at < 120000;       // after the password the website asks for the code
        at = code ? next : rows.length > 0 && (box.text !== "" || rows[0].best > 0) ? 0 : -1;
        if (!turned) what = code ? "code" : usual;
    }
    function move(n) { if (rows.length === 0) return; picked = true; at = Math.max(0, Math.min(rows.length - 1, at + n)); }
    function turn(n) {
        if (kinds.length === 0) return;
        turned = true;
        what = kinds[(kinds.indexOf(kind) + n + kinds.length) % kinds.length];
    }
    function go(enter) { if (row !== null && kind !== "") cards.go(row, kind, enter); }

    function press(event) {
        const enter = event.key === Qt.Key_Return || event.key === Qt.Key_Enter;
        if (event.key === Qt.Key_Escape) cards.closeType();
        else if (event.key === Qt.Key_Down) move(1);
        else if (event.key === Qt.Key_Up) move(-1);
        else if (event.key === Qt.Key_Tab) turn(1);
        else if (event.key === Qt.Key_Backtab) turn(-1);
        else if (enter) {
            const mods = event.modifiers & ~Qt.KeypadModifier;
            if (!event.isAutoRepeat && row !== null && (mods === Qt.NoModifier || mods === Qt.ControlModifier)) {
                armed = { enter: mods === Qt.ControlModifier };
                held = mods === Qt.ControlModifier ? [event.key, Qt.Key_Control] : [event.key];
            }
        } else return;
        event.accepted = true;
    }
    function release(event) {
        if (event.isAutoRepeat || armed === null) return;
        held = held.filter(k => k !== event.key);
        if (held.length > 0) return;
        const a = armed;
        armed = null;
        go(a.enter);
    }

    MouseArea { anchors.fill: parent }              // clicks on the card do not close it

    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 18 }
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            T { text: FilesText.iconKey; font.pixelSize: 16; color: Theme.sub }
            T { text: card.win !== null ? I18n.tr("Type into") : I18n.tr("Copy a password"); font.weight: Font.DemiBold }
            T { Layout.fillWidth: true; text: card.win?.title || card.win?.class || ""; color: Theme.sub; elide: Text.ElideRight }
        }
        T { visible: text !== ""; Layout.fillWidth: true; text: card.cards.note; color: Theme.amber; wrapMode: Text.Wrap }

        VaultAsk { id: ask; Layout.fillWidth: true; why: I18n.tr("The vault is locked."); onCancelled: card.cards.closeType() }

        ColumnLayout {
            visible: Vault.open
            Layout.fillWidth: true
            spacing: 10

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 38
                color: Theme.bgAlt
                border { width: 1; color: Theme.line }
                TextInput {
                    id: box
                    anchors { fill: parent; leftMargin: 14; rightMargin: 14 }
                    verticalAlignment: TextInput.AlignVCenter
                    color: Theme.text
                    font { family: Theme.font; pixelSize: 14 }
                    clip: true
                    onTextChanged: { card.picked = false; card.first(); Vault.store.touch(); }
                    Keys.priority: Keys.BeforeItem
                    Keys.onPressed: event => card.press(event)
                    Keys.onReleased: event => card.release(event)
                }
                T { visible: box.text === ""; anchors { left: parent.left; leftMargin: 14; verticalCenter: parent.verticalCenter } text: I18n.tr("Search passwords"); color: Theme.dim }
            }

            ListView {
                id: list
                Layout.fillWidth: true
                implicitHeight: Math.min(5, Math.max(1, card.rows.length)) * 44
                clip: true
                model: card.rows
                boundsBehavior: Flickable.StopAtBounds
                currentIndex: card.at
                onCurrentIndexChanged: if (currentIndex >= 0) positionViewAtIndex(currentIndex, ListView.Contain)
                delegate: Rectangle {
                    id: line
                    required property var modelData
                    required property int index
                    width: ListView.view.width
                    height: 44
                    color: index === card.at ? Theme.tint(0.26) : hit.containsMouse ? Theme.line : "transparent"
                    RowLayout {
                        anchors { fill: parent; leftMargin: 12; rightMargin: 12 }
                        spacing: 10
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            T { Layout.fillWidth: true; text: line.modelData.title; elide: Text.ElideRight }
                            T { visible: text !== ""; Layout.fillWidth: true; text: [line.modelData.user, V.host(line.modelData.url)].filter(x => x !== "").join("  ·  "); color: Theme.dim; font.pixelSize: 11; elide: Text.ElideRight }
                        }
                        T { visible: line.modelData.best > 0 && line.modelData.best === card.rows[0]?.best; text: I18n.tr("fits the window"); color: Theme.green; font.pixelSize: 10 }
                        T { visible: line.modelData.code; text: "2FA"; color: Theme.dim; font.pixelSize: 10 }
                    }
                    MouseArea {
                        id: hit
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: mouse => { if (mouse.modifiers !== Qt.NoModifier) return; card.picked = true; card.at = line.index; card.go(false); }
                    }
                }
                T {
                    visible: card.rows.length === 0
                    anchors.centerIn: parent
                    text: Vault.bad !== "" ? Vault.bad : Vault.have.logins !== true ? I18n.tr("Loading ...") : Vault.logins.length === 0 ? I18n.tr("There are no passwords in the vault yet.") : I18n.tr("Nothing found.")
                    color: Theme.dim
                }
            }

            // what is typed
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Repeater {
                    model: [["both", I18n.tr("Name and password")], ["user", I18n.tr("Name")], ["password", I18n.tr("Password")], ["code", I18n.tr("2FA code")]].filter(k => card.win !== null || k[0] !== "both")
                    Rectangle {
                        id: chip
                        required property var modelData
                        readonly property bool on: card.kind === modelData[0]
                        implicitWidth: word.implicitWidth + 18
                        implicitHeight: 24
                        opacity: card.kinds.indexOf(modelData[0]) >= 0 ? 1 : 0.35
                        color: on ? Theme.tint(0.26) : "transparent"
                        border { width: 1; color: on ? Theme.accent : Theme.line }
                        T { id: word; anchors.centerIn: parent; text: chip.modelData[1]; font.pixelSize: 11; color: chip.on ? Theme.text : Theme.sub }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: { if (card.kinds.indexOf(chip.modelData[0]) >= 0) { card.turned = true; card.what = chip.modelData[0]; } box.forceActiveFocus(); } }
                    }
                }
                Item { Layout.fillWidth: true }
                AppsButton { visible: Vault.have.logins === true && Vault.logins.length === 0; label: I18n.tr("New login"); onClicked: { card.cards.closeType(); Vault.show("logins"); } }
            }
            T {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                font.pixelSize: 11
                color: Theme.dim
                text: card.win === null ? I18n.tr("No window is in front, so Enter copies it. Tab: what is copied.")
                                        : I18n.tr("Enter types it. Tab: what is typed. Ctrl+Enter presses Enter afterwards.")
            }
            T {
                visible: V.isBrowser(card.win)
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                font.pixelSize: 11
                color: Theme.amber
                text: I18n.tr("A website can call itself whatever it wants: look at its address before you press Enter.")
            }
        }
    }
}
