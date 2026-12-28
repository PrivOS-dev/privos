import QtQuick
import QtQuick.Layouts

// One download of the queue: what, how far, and what can be done with it (the model's roles are the properties below)
Rectangle {
    id: row
    required property int jid
    required property string kind
    required property string title
    required property string jstate
    required property int percent
    required property string speed
    required property string line
    required property string error
    required property int attempts
    required property int itemNow
    required property int itemAll

    readonly property bool going: jstate === "running" || jstate === "starting"
    readonly property bool over: jstate === "done" || jstate === "failed" || jstate === "cancelled"

    Layout.fillWidth: true
    implicitHeight: lay.implicitHeight + 26
    radius: Theme.radius
    color: Theme.bgAlt
    border.color: jstate === "failed" ? Qt.rgba(Theme.red.r, Theme.red.g, Theme.red.b, 0.6) : Theme.edge
    border.width: 1

    ColumnLayout {
        id: lay
        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 14 }
        spacing: 8
        RowLayout {
            spacing: 10
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 1
                T { Layout.fillWidth: true; text: row.title; font.weight: Font.DemiBold; elide: Text.ElideRight }
                T {
                    Layout.fillWidth: true
                    text: AppsText.jobKind(row.kind) + (row.itemAll > 1 ? "  ·  %1 / %2".arg(row.itemNow).arg(row.itemAll) : "")
                    color: Theme.dim
                    font.pixelSize: 11
                }
            }
            T {
                text: AppsText.jobState({ state: row.jstate, percent: row.percent })
                color: row.jstate === "failed" ? Theme.red : row.jstate === "done" ? Theme.green : row.going ? Theme.text : Theme.dim
            }
            AppsButton { visible: row.going || row.jstate === "queued"; label: I18n.tr("Pause"); onClicked: AppsStore.control(row.jid, "pause") }
            AppsButton { visible: row.jstate === "paused"; label: I18n.tr("Resume"); kind: "primary"; onClicked: AppsStore.control(row.jid, "resume") }
            AppsButton { visible: row.jstate === "failed" || row.jstate === "cancelled"; label: I18n.tr("Try again"); kind: "primary"; onClicked: AppsStore.control(row.jid, "retry") }
            AppsButton { visible: !row.over; label: I18n.tr("Cancel"); kind: "danger"; onClicked: AppsStore.control(row.jid, "cancel") }
            AppsButton { visible: row.over; label: I18n.tr("Remove from list"); onClicked: AppsStore.control(row.jid, "remove") }
        }
        AppsBar {
            Layout.fillWidth: true
            visible: !row.over
            value: row.percent / 100
            busy: row.going && row.percent === 0
            tint: row.jstate === "paused" ? Theme.dim : Theme.accent
        }
        T {
            Layout.fillWidth: true
            visible: text !== ""
            text: row.jstate === "failed" ? row.error : row.going ? (row.speed !== "" ? row.speed + "  ·  " : "") + row.line : ""
            color: row.jstate === "failed" ? Theme.red : Theme.dim
            font.pixelSize: 11
            wrapMode: Text.Wrap
            maximumLineCount: 3
            elide: Text.ElideRight
        }
    }
}
