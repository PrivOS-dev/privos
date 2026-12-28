import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Widgets

// The lower part of the Files window while it asks which file an app may have (Portal.qml): the name to save as, the kinds of files the app wants, what
// else it wants to know, who asks, and the two buttons
Rectangle {
    id: pb
    required property FilesStore store
    readonly property var pick: store.pick ?? ({ mode: "open", many: false, app: "", names: [], filters: [], choices: [], label: "" })
    readonly property bool saving: pick.mode === "save"
    readonly property bool typing: name.input.activeFocus
    signal cancelled()

    readonly property string question: {
        const app = pick.app !== "" ? pick.app : I18n.tr("A program");
        switch (pick.mode) {
        case "save": return I18n.tr("%1 wants to save a file").arg(app);
        case "files": return I18n.tr("%1 wants to save %2 files in a folder").arg(app).arg(pick.names.length);
        case "folder": return I18n.tr("%1 asks for a folder").arg(app);
        default: return pick.many ? I18n.tr("%1 asks for files").arg(app) : I18n.tr("%1 asks for a file").arg(app);
        }
    }

    color: Theme.bgAlt
    implicitHeight: col.implicitHeight + 24
    Rectangle { anchors { left: parent.left; right: parent.right; top: parent.top } height: 1; color: Theme.line }

    onVisibleChanged: if (visible && saving) focusName.restart()
    Component.onCompleted: if (visible && saving) focusName.restart()
    Timer {
        id: focusName
        interval: 80
        onTriggered: {
            name.input.forceActiveFocus();
            const dot = name.text.lastIndexOf(".");
            name.input.select(0, dot > 0 ? dot : name.text.length);
        }
    }
    Connections {
        target: pb.store
        function onPickNameChanged() { if (name.text !== pb.store.pickName) name.text = pb.store.pickName; }
    }

    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12 }
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            GwField {
                id: name
                visible: pb.saving
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                implicitHeight: 30
                text: pb.store.pickName
                placeholder: I18n.tr("Name of the file")
                focusColor: Theme.accent
                onTextChanged: if (pb.store.pickName !== text) pb.store.pickName = text
                onAccepted: pb.store.pickSubmit()
                onCancelled: pb.cancelled()
            }
            Item { visible: !pb.saving; Layout.fillWidth: true }
            FilesButton {
                Layout.alignment: Qt.AlignTop
                icon: FilesText.iconFolderPlus
                label: I18n.tr("New folder")
                enabled: pb.store.loaded && pb.store.results === null
                onClicked: pb.store.askNewFolder()
            }
            FilesButton {
                Layout.alignment: Qt.AlignTop
                icon: pb.store.showHidden ? FilesText.iconEye : FilesText.iconEyeOff
                label: I18n.tr("Hidden files")
                on: pb.store.showHidden
                onClicked: pb.store.showHidden = !pb.store.showHidden
            }
            SetDropdown {
                visible: pb.pick.filters.length > 1
                Layout.alignment: Qt.AlignTop
                options: pb.pick.filters.map((f, i) => ({ value: i, label: f.name }))
                current: pb.store.pickFilter
                minWidth: 200
                onPicked: value => pb.store.pickFilter = value
            }
        }

        // what the app asks besides: [id, its text, [[value, text], ...] or nothing for yes and no, what it takes by itself]
        Flow {
            visible: pb.pick.choices.length > 0
            Layout.fillWidth: true
            spacing: 18
            Repeater {
                model: pb.pick.choices
                RowLayout {
                    id: more
                    required property var modelData
                    readonly property var value: pb.store.pickChosen[modelData[0]]
                    spacing: 10
                    SetSwitch {
                        visible: more.modelData[2].length === 0
                        checked: more.value === "true"
                        onToggled: value => pb.store.choose(more.modelData[0], value ? "true" : "false")
                    }
                    T { text: more.modelData[1]; color: Theme.sub }
                    SetDropdown {
                        visible: more.modelData[2].length > 0
                        options: more.modelData[2].map(o => ({ value: o[0], label: o[1] }))
                        current: more.value
                        onPicked: value => pb.store.choose(more.modelData[0], value)
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            IconImage { implicitSize: 28; source: Quickshell.iconPath(pb.pick.icon ?? "", "application-x-executable") }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    T { text: pb.question; font.weight: Font.DemiBold }
                    T { Layout.fillWidth: true; text: pb.pick.title ? "“" + pb.pick.title.replace(/\s+/g, " ") + "”" : ""; color: Theme.dim; elide: Text.ElideRight }       // (what the app itself says)
                }
                T {
                    Layout.fillWidth: true
                    text: pb.store.notice !== "" ? pb.store.notice : pb.pick.boxed === false ? "" : pb.pick.mode === "folder" ? I18n.tr("It may then read and change everything in that folder.")
                        : pb.saving || pb.pick.mode === "files" ? I18n.tr("It gets this one place and sees nothing else.") : I18n.tr("It gets what you choose here and sees nothing else.")
                    visible: text !== ""
                    color: pb.store.notice !== "" ? Theme.amber : Theme.dim
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
            }
            AppsButton { label: I18n.tr("Cancel"); onClicked: pb.cancelled() }
            AppsButton {
                label: pb.pick.label !== "" ? pb.pick.label : pb.saving || pb.pick.mode === "files" ? I18n.tr("Save") : pb.pick.mode === "folder" ? I18n.tr("Choose this folder") : I18n.tr("Open")
                kind: "primary"
                enabled: pb.store.pickReady
                onClicked: pb.store.pickSubmit()
            }
        }
    }
}
