import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Widgets

// A question of an app that is about no file: which program shall open something, or whether the app may do something (see Portal.qml)
Item {
    id: card
    required property var q
    signal answered(var o)
    implicitWidth: 460
    implicitHeight: col.implicitHeight + 44
    focus: true

    readonly property bool which: q !== null && q.kind === "app"
    readonly property var asker: q !== null ? entryOf(q.app) : null
    readonly property string who: asker?.name ?? (q !== null && q.app !== "" ? q.app : I18n.tr("A program"))
    readonly property var apps: which ? q.apps.map(id => entryOf(id)).filter(e => e) : []
    function entryOf(id) { return DesktopEntries.applications.values.find(a => a.id === id) ?? null; }
    property var chosen: ({})
    property int at: 0
    onAppsChanged: at = Math.max(0, apps.findIndex(e => e.id === q.last))
    Component.onCompleted: {
        const c = {};
        if (q !== null) for (const x of q.choices) c[x[0]] = x[3] !== "" ? x[3] : x[2].length > 0 ? x[2][0][0] : "false";
        chosen = c;
        forceActiveFocus();
    }
    function choose(id, value) { const c = Object.assign({}, chosen); c[id] = value; chosen = c; }
    function yes() {
        if (which && apps.length === 0) return;
        card.answered(which ? { response: 0, choice: apps[at].id } : { response: 0, choices: Object.entries(chosen) });
    }
    function no() { card.answered({ response: 1 }); }
    Keys.onEscapePressed: no()
    Keys.onReturnPressed: if (which) yes()               // (whether an app may do something is not answered by a key that was meant for something else)
    Keys.onEnterPressed: if (which) yes()
    Keys.onDownPressed: if (which) at = Math.min(apps.length - 1, at + 1)
    Keys.onUpPressed: if (which) at = Math.max(0, at - 1)

    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 22 }
        spacing: 14

        RowLayout {
            Layout.fillWidth: true
            spacing: 14
            IconImage { implicitSize: 40; source: Quickshell.iconPath(card.asker?.icon ?? "", "application-x-executable"); Layout.alignment: Qt.AlignTop }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6
                T {
                    Layout.fillWidth: true
                    text: card.which ? I18n.tr("%1 wants to open something").arg(card.who) : I18n.tr("%1 asks").arg(card.who)
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    wrapMode: Text.Wrap
                }
                T { visible: text !== ""; Layout.fillWidth: true; text: card.which ? card.q.what : card.q?.title ?? ""; textFormat: Text.PlainText; color: Theme.sub; wrapMode: Text.WrapAnywhere; maximumLineCount: 3; elide: Text.ElideRight }
                T { visible: text !== ""; Layout.fillWidth: true; text: card.which ? "" : [card.q?.subtitle ?? "", card.q?.body ?? ""].filter(x => x !== "").join("\n"); textFormat: Text.PlainText; color: Theme.dim; wrapMode: Text.Wrap; maximumLineCount: 8; elide: Text.ElideRight }
            }
        }

        // the programs that can open it
        T { visible: card.which && card.apps.length === 0; Layout.fillWidth: true; text: I18n.tr("No program here can open this. The Apps window (Super+A) may have one."); color: Theme.amber; wrapMode: Text.Wrap }
        ListView {
            id: list
            visible: card.apps.length > 0
            Layout.fillWidth: true
            implicitHeight: Math.min(7, card.apps.length) * 40
            model: card.apps
            currentIndex: card.at
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            delegate: Rectangle {
                id: row
                required property var modelData
                required property int index
                width: list.width
                height: 40
                radius: Theme.radius
                color: index === card.at ? Theme.tint(0.26) : hit.containsMouse ? Theme.line : "transparent"
                RowLayout {
                    anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                    spacing: 12
                    IconImage { implicitSize: 24; source: Quickshell.iconPath(row.modelData.icon, "application-x-executable") }
                    T { Layout.fillWidth: true; text: row.modelData.name; elide: Text.ElideRight }
                }
                MouseArea { id: hit; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: card.at = row.index; onDoubleClicked: { card.at = row.index; card.yes(); } }
            }
        }

        // what it asks besides
        Repeater {
            model: card.which || card.q === null ? [] : card.q.choices
            RowLayout {
                id: more
                required property var modelData
                Layout.fillWidth: true
                spacing: 10
                T { Layout.fillWidth: true; text: more.modelData[1]; textFormat: Text.PlainText; color: Theme.sub; wrapMode: Text.Wrap }
                SetSwitch { visible: more.modelData[2].length === 0; checked: card.chosen[more.modelData[0]] === "true"; onToggled: value => card.choose(more.modelData[0], value ? "true" : "false") }
                SetDropdown {
                    visible: more.modelData[2].length > 0
                    options: more.modelData[2].map(o => ({ value: o[0], label: o[1] }))
                    current: card.chosen[more.modelData[0]]
                    onPicked: value => card.choose(more.modelData[0], value)
                }
            }
        }

        RowLayout {
            Layout.alignment: Qt.AlignRight
            spacing: 8
            AppsButton { label: card.which ? I18n.tr("Cancel") : card.q?.no || I18n.tr("No"); onClicked: card.no() }
            AppsButton { label: card.which ? I18n.tr("Open") : card.q?.yes || I18n.tr("Allow"); kind: "primary"; enabled: !card.which || card.apps.length > 0; onClicked: card.yes() }
        }
    }
}
