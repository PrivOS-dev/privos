import QtQuick
import QtQuick.Layouts

// A page of the Apps window that scrolls: put the content inside (a column; the width is the page's width without the margins)
Item {
    id: pg
    default property alias content: col.data
    property alias spacing: col.spacing
    property alias flick: fl
    property int margin: 28

    Flickable {
        id: fl
        anchors.fill: parent
        contentWidth: width
        contentHeight: col.implicitHeight + 40
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: col
            x: pg.margin
            y: 18
            width: fl.width - 2 * pg.margin
            spacing: 14
        }
    }
    // scroll bar
    Rectangle {
        visible: fl.contentHeight > fl.height
        anchors.right: parent.right
        anchors.rightMargin: 6
        y: fl.visibleArea.yPosition * fl.height
        width: 4
        height: Math.max(24, fl.visibleArea.heightRatio * fl.height)
        radius: Theme.radius
        color: Theme.line
    }
}
