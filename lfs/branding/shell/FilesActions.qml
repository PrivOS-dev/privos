import QtQuick
import QtQuick.Layouts

// What can be done with the chosen items: a row of buttons below the tool bar. (Every one also has a key: see FilesView.)
Rectangle {
    id: act
    required property FilesStore store
    color: Theme.bg
    implicitHeight: 40

    // how much fits next to the icons: every word, the more important ones, or none
    FontMetrics { id: fm; font { family: Theme.font; pixelSize: Theme.fontSize } }
    function room(words, icons) { return words.reduce((a, w) => a + fm.advanceWidth(w) + 6, 0) + icons * 37 + 62; }
    readonly property real most: room([I18n.tr("New folder"), I18n.tr("Copy"), I18n.tr("Cut"), I18n.tr("Paste") + " 99", I18n.tr("Rename"), I18n.tr("Delete"), I18n.tr("Open")], Sharing.possible ? 10 : 9)
    readonly property bool compact: width < most                      // icons only
    readonly property bool wide: width >= most + room([I18n.tr("Hidden files")].concat(Sharing.possible ? [I18n.tr("From the phone")] : []), 0) - 62
    readonly property var sel: act.store.selectedRows
    readonly property bool here: !act.store.lockPage && act.store.results === null && act.store.loaded
    function word(s) { return compact ? "" : s; }

    Rectangle { anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 14; rightMargin: 14 } height: 1; color: Theme.line }

    RowLayout {
        anchors { fill: parent; leftMargin: 12; rightMargin: 14; bottomMargin: 1 }
        spacing: 2

        FilesButton { icon: FilesText.iconFolderPlus; label: I18n.tr("New folder"); enabled: act.here && act.store.job === null; onClicked: act.store.askNewFolder() }
        Rectangle { width: 1; Layout.preferredHeight: 18; Layout.leftMargin: 6; Layout.rightMargin: 6; color: Theme.line }
        FilesButton { icon: FilesText.iconCopy; label: act.word(I18n.tr("Copy")); enabled: act.sel.length > 0; onClicked: act.store.copySelected(false) }
        FilesButton { icon: FilesText.iconCut; label: act.word(I18n.tr("Cut")); enabled: act.sel.length > 0; onClicked: act.store.copySelected(true) }
        FilesButton {
            icon: FilesText.iconPaste
            label: (act.store.clip.items.length > 0 ? act.word(I18n.tr("Paste")) + (act.compact ? "" : " ") + act.store.clip.items.length : act.word(I18n.tr("Paste")))
            enabled: act.store.clip.items.length > 0 && act.here && act.store.job === null
            onClicked: act.store.paste()
        }
        Rectangle { width: 1; Layout.preferredHeight: 18; Layout.leftMargin: 6; Layout.rightMargin: 6; color: Theme.line }
        FilesButton { icon: FilesText.iconRename; label: act.word(I18n.tr("Rename")); enabled: act.sel.length === 1 && act.store.job === null; onClicked: act.store.askRename() }
        FilesButton { icon: FilesText.iconDelete; label: act.word(I18n.tr("Delete")); kind: "danger"; enabled: act.sel.length > 0 && act.store.job === null; onClicked: act.store.askDelete() }
        FilesButton { icon: FilesText.iconOpen; label: act.word(I18n.tr("Open")); enabled: act.sel.length === 1; onClicked: act.store.open(act.sel[0]) }

        Item { Layout.fillWidth: true }

        FilesButton {
            visible: Sharing.possible
            icon: Sharing.iconPhone
            label: act.wide ? I18n.tr("From the phone") : ""
            on: Sharing.phone !== null
            enabled: act.here
            onClicked: Sharing.askPhone(act.store.area, act.store.path)
        }
        FilesButton {
            icon: act.store.showHidden ? FilesText.iconEye : FilesText.iconEyeOff
            label: act.wide ? I18n.tr("Hidden files") : ""
            on: act.store.showHidden
            enabled: !act.store.lockPage
            onClicked: act.store.showHidden = !act.store.showHidden
        }
        FilesButton { icon: FilesText.iconRefresh; enabled: !act.store.lockPage; onClicked: { act.store.refresh(); act.store.refreshPlaces(); } }
    }
}
