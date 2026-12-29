import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Hyprland
import Quickshell.Wayland
import Quickshell.Widgets

// An app wants to see the screen (Portal.qml): which one, or only one window? This is asked every time, and nothing is chosen beforehand: a key that was meant for
// something else shares nothing.
Item {
    id: card
    required property var q
    signal answered(var o)
    implicitWidth: 768
    implicitHeight: col.implicitHeight + 44
    focus: true

    readonly property string who: Casting.nameOf(q?.app ?? "")
    readonly property var screens: q?.screens ?? []
    readonly property var windows: (q?.windows ?? []).filter(w => AppLock.lockedOne(w.app, w.app) === "")        // (of a locked app not even the title is told)
    readonly property var keys: screens.map(s => "screen:" + s).concat(windows.map(w => "window:" + w.id))
    property string chosen: ""

    Component.onCompleted: forceActiveFocus()
    function yes() { if (chosen !== "") card.answered("[SELECTION]/" + chosen); }
    function no() { card.answered({ response: 1 }); }
    function move(by) {
        const i = keys.indexOf(chosen);
        if (keys.length > 0) chosen = keys[i < 0 ? 0 : Math.max(0, Math.min(keys.length - 1, i + by))];
    }
    Keys.onEscapePressed: no()
    Keys.onReturnPressed: yes()
    Keys.onEnterPressed: yes()
    Keys.onLeftPressed: move(-1)
    Keys.onRightPressed: move(1)
    Keys.onUpPressed: move(-3)
    Keys.onDownPressed: move(3)

    component Tile: Rectangle {
        id: tile
        required property string key
        required property string name
        property string more: ""
        property string icon: ""
        property var source: null
        readonly property bool on: card.chosen === key
        implicitWidth: 232
        implicitHeight: 176
        radius: Theme.radius
        color: on ? Theme.tint(0.22) : area.containsMouse ? Theme.line : Theme.bgAlt
        border { width: on ? 2 : 1; color: on ? Theme.accent : Theme.edge }
        onOnChanged: if (on) area.show()

        Item {
            id: frame
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 10 }
            height: 117
            ScreencopyView {
                id: view
                anchors.centerIn: parent
                captureSource: tile.source
                constraintSize: Qt.size(frame.width, frame.height)
            }
            IconImage { anchors.centerIn: parent; visible: !view.hasContent; implicitSize: 40; source: Quickshell.iconPath(tile.icon, "video-display") }
        }
        RowLayout {
            anchors { left: parent.left; right: parent.right; top: frame.bottom; bottom: parent.bottom; leftMargin: 10; rightMargin: 10 }
            spacing: 8
            IconImage { visible: tile.icon !== ""; implicitSize: 20; source: Quickshell.iconPath(tile.icon, "application-x-executable") }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 1
                T { Layout.fillWidth: true; text: tile.name; elide: Text.ElideRight; font.pixelSize: 12 }
                T { visible: text !== ""; Layout.fillWidth: true; text: tile.more; elide: Text.ElideRight; font.pixelSize: 11; color: Theme.dim }
            }
        }
        MouseArea {
            id: area
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: card.chosen = tile.key
            onDoubleClicked: { card.chosen = tile.key; card.yes(); }
            function show() {
                const y = tile.mapToItem(all, 0, 0).y;
                if (y < scroll.contentY) scroll.contentY = Math.max(0, y - 8);
                else if (y + tile.height > scroll.contentY + scroll.height) scroll.contentY = y + tile.height + 8 - scroll.height;
            }
        }
    }
    component Head: T { font.pixelSize: 11; color: Theme.dim }

    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 22 }
        spacing: 14

        RowLayout {
            Layout.fillWidth: true
            spacing: 14
            IconImage { implicitSize: 40; source: Quickshell.iconPath(Casting.entryOf(card.q?.app ?? "")?.icon ?? "", "application-x-executable"); Layout.alignment: Qt.AlignTop }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6
                T { Layout.fillWidth: true; text: I18n.tr("%1 wants to see your screen").arg(card.who); font.pixelSize: 15; font.weight: Font.DemiBold; wrapMode: Text.Wrap }
                T {
                    Layout.fillWidth: true
                    text: I18n.tr("Choose what it may see. It sees that until you end it; for so long there is a red sign in the bar. Notifications and your open vault are black for the others.")
                    color: Theme.sub
                    wrapMode: Text.Wrap
                }
            }
        }

        Flickable {
            id: scroll
            Layout.fillWidth: true
            implicitHeight: Math.min(468, all.implicitHeight)          // (a row that goes on below is seen to do so)
            contentHeight: all.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            Column {
                id: all
                width: scroll.width
                spacing: 10
                Head { visible: card.screens.length > 0; text: card.screens.length > 1 ? I18n.tr("A whole screen") : I18n.tr("The whole screen") }
                Grid {
                    columns: 3
                    spacing: 12
                    Repeater {
                        model: card.screens
                        Tile {
                            required property var modelData
                            readonly property var info: Screens.info(modelData)
                            key: "screen:" + modelData
                            name: info?.model || modelData
                            more: info ? (info.model ? modelData + " · " : "") + info.width + " × " + info.height : ""
                            source: Screens.byName(modelData)
                        }
                    }
                }
                Item { visible: card.screens.length > 0 && card.windows.length > 0; width: 1; height: 2 }
                Head { visible: card.windows.length > 0; text: I18n.tr("Only one window") }
                Grid {
                    columns: 3
                    spacing: 12
                    Repeater {
                        model: card.windows
                        Tile {
                            required property var modelData
                            key: "window:" + modelData.id
                            name: modelData.title || modelData.app
                            readonly property var entry: DesktopEntries.applications.values.length > 0 ? DesktopEntries.heuristicLookup(modelData.app) : null
                            more: entry?.name ?? modelData.app
                            icon: entry?.icon || "application-x-executable"
                            source: Hyprland.toplevels.values.find(t => t.address.replace(/^0x/, "") === modelData.address)?.wayland ?? null
                        }
                    }
                }
            }
        }
        T { visible: card.keys.length === 0; Layout.fillWidth: true; text: I18n.tr("There is no window that could be shared."); color: Theme.amber; wrapMode: Text.Wrap }

        RowLayout {
            Layout.alignment: Qt.AlignRight
            spacing: 8
            AppsButton { label: I18n.tr("Cancel"); onClicked: card.no() }
            AppsButton { label: I18n.tr("Share the screen"); kind: "primary"; enabled: card.chosen !== ""; onClicked: card.yes() }
        }
    }
}
