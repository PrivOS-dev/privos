import QtQuick
import QtQuick.Layouts
import Quickshell.Widgets
import "applock.js" as Rules

// The card of AppLockPrompt.qml (a file of its own so that the preview on the host can show it)
Rectangle {
    id: card
    readonly property bool settings: AppLock.asking === "settings"
    property bool failed: false

    width: 360
    height: col.implicitHeight + 44
    radius: Theme.radius
    color: Theme.bg
    border { width: 1; color: Theme.edge }

    MouseArea { anchors.fill: parent }              // clicks on the card do not close it

    transform: Translate { id: moved }
    Connections { target: AppLock; function onWrong() { card.failed = true; shake.restart(); } }
    SequentialAnimation {
        id: shake
        NumberAnimation { target: moved; property: "x"; to: -12; duration: Theme.dur(50) }
        NumberAnimation { target: moved; property: "x"; to: 10; duration: Theme.dur(70) }
        NumberAnimation { target: moved; property: "x"; to: -6; duration: Theme.dur(60) }
        NumberAnimation { target: moved; property: "x"; to: 0; duration: Theme.dur(50) }
    }

    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 22 }
        spacing: 12

        Item {
            Layout.alignment: Qt.AlignHCenter
            implicitWidth: 52
            implicitHeight: 52
            IconImage { visible: !card.settings; anchors.fill: parent; source: card.settings ? "" : AppLock.iconOf(AppLock.asking) }
            T { visible: card.settings; anchors.centerIn: parent; text: Theme.iconLock; font.pixelSize: 38; color: Theme.sub }
        }
        T {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            text: card.settings ? I18n.tr("App lock") : I18n.tr("%1 is locked").replace("%1", AppLock.nameOf(AppLock.asking))
            font { pixelSize: 16; weight: Font.DemiBold }
            wrapMode: Text.Wrap
        }

        GwField {
            id: field
            Layout.fillWidth: true
            implicitHeight: 40
            secret: true
            focusColor: Theme.accent
            centered: true
            input.font.pixelSize: 18
            input.cursorDelegate: Rectangle { width: 1; color: Theme.text; visible: field.text !== "" }     // (it would stand in the word "PIN")
            input.enabled: !AppLock.busy && AppLock.left === 0
            input.inputMethodHints: AppLock.withPassword ? Qt.ImhNone : Qt.ImhDigitsOnly
            input.onEnabledChanged: if (input.enabled) input.forceActiveFocus()
            placeholder: AppLock.withPassword ? I18n.tr("password of this account") : "PIN"
            onAccepted: { const t = text; text = ""; card.failed = false; AppLock.answer(t); }
            onCancelled: AppLock.dismiss()
            Component.onCompleted: input.forceActiveFocus()
        }
        T {
            Layout.fillWidth: true
            Layout.preferredHeight: 16
            horizontalAlignment: Text.AlignHCenter
            font.pixelSize: 12
            color: AppLock.busy ? Theme.sub : Theme.red
            text: AppLock.busy ? I18n.tr("checking ...")
                : AppLock.left > 0 ? I18n.tr("Too many wrong tries. Go on in %1.").replace("%1", Rules.clock(AppLock.left))
                : card.failed ? (AppLock.withPassword ? I18n.tr("wrong password") : I18n.tr("wrong PIN")) : ""
        }
        T {
            Layout.alignment: Qt.AlignHCenter
            text: AppLock.withPassword ? I18n.tr("Use the PIN") : I18n.tr("Forgot the PIN? Use the password of this account.")
            color: area.containsMouse ? Theme.text : Theme.dim
            font.pixelSize: 11
            MouseArea {
                id: area
                anchors { fill: parent; margins: -6 }
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: { card.failed = false; field.text = ""; AppLock.withPassword = !AppLock.withPassword; field.input.forceActiveFocus(); }
            }
        }
    }
}
