import QtQuick
import QtQuick.Layouts

// What the chosen file looks like: the start of a text, a picture, or the word that there is nothing to show
Rectangle {
    id: pv
    required property FilesStore store
    color: Theme.bgAlt

    readonly property var p: pv.store.preview
    readonly property string kind: p ? p.kind : ""
    readonly property bool isImage: kind === "image"
    readonly property bool isText: kind === "text"
    readonly property string note: {
        switch (kind) {
        case "binary":
        case "none": return I18n.tr("There is no preview for this kind of file.");
        case "toolarge": return I18n.tr("This file is too large to preview.");
        case "error": return p.text;
        default: return "";
        }
    }

    Rectangle { anchors { left: parent.left; top: parent.top; bottom: parent.bottom } width: 1; color: Theme.line }

    ColumnLayout {
        anchors { fill: parent; margins: 16; leftMargin: 18 }
        spacing: 10

        T {
            Layout.fillWidth: true
            text: pv.p ? pv.p.name : ""
            font.weight: Font.DemiBold
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        T {
            Layout.fillWidth: true
            text: pv.p ? [FilesText.kind(pv.p.row), FilesText.size(pv.p.row.size), FilesText.date(pv.p.row.mtime)].filter(x => x !== "").join("  ·  ") : ""
            color: Theme.dim
            font.pixelSize: 11
            wrapMode: Text.Wrap
        }

        Item {
            visible: pv.isImage
            Layout.fillWidth: true
            Layout.fillHeight: true
            Image {
                anchors.fill: parent
                source: pv.isImage ? pv.store.fileUrl(pv.p.path) : ""
                fillMode: Image.PreserveAspectFit
                horizontalAlignment: Image.AlignLeft
                verticalAlignment: Image.AlignTop
                asynchronous: true
                cache: false
                sourceSize.width: 640
                sourceSize.height: 640
            }
        }

        Flickable {
            id: fl
            visible: pv.isText
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: width
            contentHeight: body.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            T {
                id: body
                width: fl.width
                text: pv.isText ? pv.p.text : ""
                font.pixelSize: 11
                color: Theme.sub
                wrapMode: Text.WrapAnywhere
                verticalAlignment: Text.AlignTop
            }
        }

        T { visible: pv.isText && pv.p.truncated; Layout.fillWidth: true; text: I18n.tr("Only the beginning is shown."); color: Theme.dim; font.pixelSize: 10 }
        T {
            visible: pv.note !== ""
            Layout.fillWidth: true
            text: pv.note
            color: pv.kind === "error" ? Theme.red : Theme.dim
            wrapMode: Text.Wrap
        }
        Item { visible: pv.note !== ""; Layout.fillHeight: true }

        T {
            visible: pv.isImage && pv.store.area === "vault"
            Layout.fillWidth: true
            text: I18n.tr("A plain copy of this picture is kept in memory until the vault is locked.")
            color: Theme.amber
            font.pixelSize: 10
            wrapMode: Text.Wrap
        }

        RowLayout {
            spacing: 8
            AppsButton { label: I18n.tr("Open"); onClicked: pv.store.open(pv.p.row) }
            AppsButton { visible: pv.isImage && pv.store.area === "open"; label: I18n.tr("Edit"); onClicked: Session.shotEdit = pv.p.path }
            AppsButton { visible: pv.store.results !== null; label: I18n.tr("Show in folder"); onClicked: pv.store.showRow(pv.p.row) }
        }
    }
}
