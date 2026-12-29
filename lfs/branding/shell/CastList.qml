import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Widgets

// Which app sees what, and the button that ends it (CastPanel.qml shows it under the red sign in the bar)
Rectangle {
    width: 360
    implicitHeight: col.implicitHeight + 28
    color: Theme.bg
    border { width: 1; color: Theme.red }
    radius: Theme.radius
    MouseArea { anchors.fill: parent }          // a click on the card does not close it

    ColumnLayout {
        id: col
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 14 }
        spacing: 16
        Repeater {
            model: Casting.list
            RowLayout {
                id: one
                required property var modelData
                Layout.fillWidth: true
                spacing: 12
                IconImage { implicitSize: 32; source: Quickshell.iconPath(Casting.entryOf(one.modelData.app)?.icon ?? "", "application-x-executable"); Layout.alignment: Qt.AlignTop }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    T {
                        Layout.fillWidth: true
                        text: (one.modelData.what === "window" ? I18n.tr("%1 sees a window") : I18n.tr("%1 sees your screen")).arg(Casting.nameOf(one.modelData.app))
                        font.weight: Font.DemiBold
                        wrapMode: Text.Wrap
                    }
                    T { visible: text !== ""; Layout.fillWidth: true; text: one.modelData.name; color: Theme.sub; elide: Text.ElideRight }
                    AppsButton { Layout.topMargin: 4; label: I18n.tr("Stop sharing"); kind: "danger"; onClicked: Casting.stop(one.modelData) }
                }
            }
        }
    }
}
