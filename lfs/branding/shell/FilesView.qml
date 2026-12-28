import QtQuick
import QtQuick.Layouts

// The inside of the Files window: the places on the left, the tool bar, the list (or the page of the closed vault) and what the chosen
// file looks like. (A separate file so that the preview on the host can show it without a window.)
// The same view asks which file an app may have (store.pick, see Portal.qml): then it has PickBar.qml below, and nothing is changed here.
Item {
    id: view
    required property FilesStore store
    focus: true
    Component.onCompleted: view.store.begin()                    // (each time the window opens)

    readonly property bool picking: store.pick !== null
    signal cancelled()                                          // (only when it asks for an app)

    // keys that belong to a text field are not ours
    readonly property bool typing: bar.searchFocused || pickBar.typing || view.store.dialog.kind !== "" || view.store.lockPage || (kept.item?.typing ?? false)

    Connections {
        target: view.store
        function onDialogChanged() { if (view.store.dialog.kind === "") view.forceActiveFocus(); }
    }

    // moving the pointer or pressing a key counts as "somebody is here": the vault locks by itself only after a while of nothing at all
    HoverHandler {
        property point last: Qt.point(-1, -1)
        onPointChanged: {
            const p = point.position;
            if (p.x === last.x && p.y === last.y) return;        // Qt reports the same spot again whenever the window repaints: that is not somebody here
            last = p;
            view.store.touch();
        }
    }

    Keys.onPressed: event => {
        view.store.touch();
        if (view.typing) { event.accepted = false; return; }
        if (event.isAutoRepeat && [Qt.Key_Return, Qt.Key_Enter, Qt.Key_Delete].indexOf(event.key) >= 0) return;      // (still held from the last question)
        const ctrl = (event.modifiers & Qt.ControlModifier) !== 0, shift = (event.modifiers & Qt.ShiftModifier) !== 0, alt = (event.modifiers & Qt.AltModifier) !== 0;
        let used = true;
        // a page of the vault (passwords, codes, notes) has keys of its own; what is about files does nothing there
        if (view.store.page !== "") {
            if (kept.item?.press(event)) return;
            if ([Qt.Key_Escape, Qt.Key_Backspace, Qt.Key_F5].indexOf(event.key) < 0 && !(ctrl && (event.key === Qt.Key_F || event.key === Qt.Key_L)) && !(alt && (event.key === Qt.Key_Left || event.key === Qt.Key_Right || event.key === Qt.Key_Up))) {
                event.accepted = false;
                return;
            }
        }
        switch (event.key) {
        case Qt.Key_Escape:
            if (view.store.query !== "") bar.clearSearch();
            else if (view.picking) view.cancelled();
            else view.store.clearSelection();
            break;
        case Qt.Key_Down: view.store.moveSelection(1, shift); break;
        case Qt.Key_Up: if (alt) view.store.up(); else view.store.moveSelection(-1, shift); break;
        case Qt.Key_Left: if (alt) view.store.back(); else used = false; break;
        case Qt.Key_Right: if (alt) view.store.forward(); else used = false; break;
        case Qt.Key_Home: view.store.moveSelection(-100000, shift); break;
        case Qt.Key_End: view.store.moveSelection(100000, shift); break;
        case Qt.Key_Backspace: view.store.up(); break;
        case Qt.Key_Return:
        case Qt.Key_Enter:
            if (view.picking) view.store.pickSubmit();
            else if (view.store.selectedRows.length === 1) view.store.open(view.store.selectedRows[0]);
            else used = false;
            break;
        case Qt.Key_Delete: if (!view.picking) view.store.askDelete(); break;
        case Qt.Key_F2: if (!view.picking) view.store.askRename(); break;
        case Qt.Key_F5: view.store.refresh(); break;
        case Qt.Key_Menu: if (!view.picking) list.ask(); break;
        case Qt.Key_F10: if (shift && !view.picking) list.ask(); else used = false; break;
        case Qt.Key_A: if (ctrl) view.store.selectAll(); else used = false; break;
        case Qt.Key_C: if (ctrl && !view.picking) view.store.copySelected(false); else used = false; break;
        case Qt.Key_X: if (ctrl && !view.picking) view.store.copySelected(true); else used = false; break;
        case Qt.Key_V: if (ctrl && !view.picking) view.store.paste(); else used = false; break;
        case Qt.Key_N: if (ctrl && shift) view.store.askNewFolder(); else used = false; break;
        case Qt.Key_F: if (ctrl) bar.focusSearch(); else used = false; break;
        case Qt.Key_H: if (ctrl) view.store.showHidden = !view.store.showHidden; else used = false; break;
        case Qt.Key_L: if (ctrl) view.store.lockVault(I18n.tr("The vault is locked.")); else used = false; break;
        default: used = false;
        }
        event.accepted = used;
    }

    FilesSide {
        id: side
        store: view.store
        anchors { left: parent.left; top: parent.top; bottom: pickBar.visible ? pickBar.top : parent.bottom }
        width: Math.min(230, parent.width * 0.28)
    }

    ColumnLayout {
        anchors { left: side.right; right: parent.right; top: parent.top; bottom: pickBar.visible ? pickBar.top : parent.bottom }
        spacing: 0

        FilesBar { id: bar; store: view.store; Layout.fillWidth: true; onSearchLeft: view.forceActiveFocus() }
        FilesActions { store: view.store; Layout.fillWidth: true; visible: !view.store.lockPage && !view.picking && view.store.page === "" }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            FilesLock { store: view.store; anchors.fill: parent; visible: view.store.lockPage }
            Loader {
                id: kept
                anchors.fill: parent
                active: view.store.page !== "" && !view.store.lockPage && !view.picking
                sourceComponent: view.store.page === "logins" ? logins : view.store.page === "codes" ? codes : notes
                Component { id: logins; VaultLogins { store: view.store; onRest: view.forceActiveFocus() } }
                Component { id: codes; VaultCodes { store: view.store; onRest: view.forceActiveFocus() } }
                Component { id: notes; VaultNotes { store: view.store; onRest: view.forceActiveFocus() } }
            }
            RowLayout {
                anchors.fill: parent
                visible: !view.store.lockPage && view.store.page === ""
                spacing: 0
                FilesList { id: list; store: view.store; Layout.fillWidth: true; Layout.fillHeight: true; onChosen: view.forceActiveFocus(); onAsked: where => menu.open(where) }
                FilesPreview {
                    store: view.store
                    visible: view.store.preview !== null && view.width >= 760      // next to a program the list needs the room
                    Layout.fillHeight: true
                    Layout.preferredWidth: Math.min(320, view.width * 0.3)
                }
            }
        }

        FilesStatus { store: view.store; Layout.fillWidth: true; visible: !view.picking }
    }

    PickBar {
        id: pickBar
        store: view.store
        visible: view.picking
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        onCancelled: view.cancelled()
    }

    FilesMenu { id: menu; store: view.store; onRest: view.forceActiveFocus() }
    FilesDialog { store: view.store; anchors.fill: parent }
}
