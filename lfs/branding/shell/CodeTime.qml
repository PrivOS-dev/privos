import QtQuick
import QtQuick.Layouts

// How long a 2FA code is good for: a bar that gets shorter, and the seconds
RowLayout {
    id: t
    property var code: null
    readonly property real seconds: code === null ? 0 : Math.max(0, (code.until - Vault.now) / 1000)
    spacing: 8
    Component.onCompleted: Vault.watching++
    Component.onDestruction: Vault.watching--
    Rectangle {
        implicitWidth: 44
        implicitHeight: 3
        color: Theme.line
        Rectangle { height: parent.height; width: parent.width * Math.min(1, t.seconds / (t.code?.period ?? 30)); color: t.seconds < 6 ? Theme.amber : Theme.soft }
    }
    T { text: Math.ceil(t.seconds) + " s"; color: t.seconds < 6 ? Theme.amber : Theme.dim; font.pixelSize: 11; Layout.preferredWidth: 30 }
}
