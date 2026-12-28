import QtQuick
import QtQuick.Layouts

// The menu of a right click in the list (or of the Menu key): what can be done with what is chosen, or with the folder when nothing is.
Item {
    id: menu
    required property FilesStore store
    property int at: -1                        // the line the arrow keys are on
    property point where
    signal rest()                              // it is closed: the keys go back to the list

    anchors.fill: parent
    visible: false
    z: 40

    readonly property var lines: {
        if (!menu.visible) return [];
        const s = menu.store, sel = s.selectedRows, one = sel.length === 1, idle = s.job === null, here = s.results === null && s.loaded, clip = s.clip.items.length, out = [];
        const add = (icon, text, run, on, tone) => out.push({ icon: icon, text: text, run: run, on: on !== false, tone: tone ?? "" });
        const gap = () => out.push({ gap: true });
        const paste = () => add(FilesText.iconPaste, clip > 0 ? I18n.tr("Paste") + " " + clip : I18n.tr("Paste"), () => s.paste(), clip > 0 && here && idle);
        if (sel.length > 0) {
            if (one) add(FilesText.iconOpen, I18n.tr("Open"), () => s.open(sel[0]));
            if (one && s.results !== null) add(FilesText.iconFolder, I18n.tr("Show its folder"), () => s.showRow(sel[0]));
            if (Sharing.possible) add(Sharing.iconSend, I18n.tr("Send over Tor"), () => {
                if (s.area === "vault") s.notify(I18n.tr("What is in the vault stays encrypted. Copy it out first to send it."), "");
                else Sharing.send(sel.map(r => r.path));
            }, true, s.area === "vault" ? "dim" : "");
            gap();
            add(FilesText.iconCut, I18n.tr("Cut"), () => s.copySelected(true));
            add(FilesText.iconCopy, I18n.tr("Copy"), () => s.copySelected(false));
            if (here) paste();
            gap();
            if (one) add(FilesText.iconRename, I18n.tr("Rename"), () => s.askRename(), idle);
            add(FilesText.iconDelete, I18n.tr("Delete"), () => s.askDelete(), idle, "danger");
        } else {
            add(FilesText.iconFolderPlus, I18n.tr("New folder"), () => s.askNewFolder(), here && idle);
            paste();
            if (Sharing.possible) add(Sharing.iconPhone, I18n.tr("Photos from the phone"), () => Sharing.askPhone(s.area, s.path), here);
            gap();
            add(s.showHidden ? FilesText.iconEye : FilesText.iconEyeOff, s.showHidden ? I18n.tr("Hide hidden files") : I18n.tr("Show hidden files"), () => { s.showHidden = !s.showHidden; });
            add(FilesText.iconRefresh, I18n.tr("Refresh"), () => { s.refresh(); s.refreshPlaces(); });
        }
        return out;
    }

    // where: a point of the window
    function open(where) {
        if (store.pick !== null || store.lockPage || store.page !== "" || store.dialog.kind !== "") return;
        menu.where = mapFromItem(null, where.x, where.y);
        at = -1;
        visible = true;
        forceActiveFocus();
        store.touch();
    }
    function close() { if (visible) { visible = false; rest(); } }
    function use(n) {
        const line = lines[n];
        if (!line || line.gap || !line.on) return;
        close();                               // (first: what it does may ask something)
        line.run();
    }
    function step(by) {
        for (let i = 0, n = at < 0 && by < 0 ? lines.length : at; i < lines.length; ++i) {
            n = (n + by + lines.length) % lines.length;
            if (!lines[n].gap && lines[n].on) { at = n; return; }
        }
    }
    Connections { target: menu.store; function onPathChanged() { menu.close(); } function onLockPageChanged() { menu.close(); } }

    Keys.onPressed: event => {
        event.accepted = true;
        switch (event.key) {
        case Qt.Key_Escape: case Qt.Key_Menu: case Qt.Key_Left: close(); break;
        case Qt.Key_Down: step(1); break;
        case Qt.Key_Up: step(-1); break;
        case Qt.Key_Home: at = -1; step(1); break;
        case Qt.Key_End: at = -1; step(-1); break;
        case Qt.Key_Return: case Qt.Key_Enter: case Qt.Key_Space: if (!event.isAutoRepeat) use(at); break;
        }
    }

    // a click beside it only closes it
    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        hoverEnabled: true
        onPressed: menu.close()
        onWheel: menu.close()
    }

    Rectangle {
        id: card
        x: Math.max(6, Math.min(menu.where.x, menu.width - width - 6))
        y: menu.where.y + height + 6 <= menu.height ? menu.where.y : Math.max(6, menu.where.y - height)
        width: Math.max(210, col.implicitWidth + 2)
        height: col.implicitHeight + 10
        color: Theme.bgAlt
        border { width: 1; color: Theme.edge }
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }

        ColumnLayout {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; topMargin: 5; leftMargin: 1; rightMargin: 1 }
            spacing: 0
            Repeater {
                model: menu.lines
                Item {
                    id: line
                    required property var modelData
                    required property int index
                    readonly property color ink: modelData.tone === "danger" ? Theme.red : modelData.tone === "dim" ? Theme.dim : Theme.text
                    Layout.fillWidth: true
                    implicitHeight: modelData.gap ? 9 : 30
                    implicitWidth: modelData.gap ? 0 : words.implicitWidth + 32
                    Rectangle { visible: line.modelData.gap === true; anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter } height: 1; color: Theme.line }
                    Rectangle {
                        visible: !line.modelData.gap
                        anchors.fill: parent
                        color: menu.at === line.index ? Theme.line : "transparent"
                        opacity: line.modelData.on ? 1 : 0.35
                        RowLayout {
                            id: words
                            anchors { left: parent.left; leftMargin: 14; verticalCenter: parent.verticalCenter }
                            spacing: 12
                            T { Layout.preferredWidth: 18; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 15; text: line.modelData.icon ?? ""; color: line.modelData.tone === "danger" ? Theme.red : Theme.sub }
                            T { text: line.modelData.text ?? ""; color: line.ink }
                        }
                        MouseArea {
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: line.modelData.on ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onEntered: menu.at = line.modelData.on ? line.index : -1
                            onClicked: menu.use(line.index)
                        }
                    }
                }
            }
        }
    }
}
