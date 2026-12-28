import QtQuick
import QtQuick.Layouts

// The inside of the Apps window: the list of pages on the left, the chosen page (or the page of one app) on the right.
// (A separate file so that the preview on the host can show it without a window.)
Item {
    id: view
    focus: true
    Keys.onEscapePressed: { if (Session.appsApp !== "") Session.appsApp = ""; else Session.appsOpen = false; }
    Component.onCompleted: AppsStore.refreshAll()      // (each time the window opens)

    readonly property var pages: [
        { id: "discover",  title: I18n.tr("Discover"),  file: "AppsDiscover.qml" },
        { id: "installed", title: I18n.tr("Installed"), file: "AppsInstalled.qml" },
        { id: "updates",   title: I18n.tr("Updates"),   file: "AppsUpdates.qml" },
        { id: "downloads", title: I18n.tr("Downloads"), file: "AppsDownloads.qml" },
        { id: "sources",   title: I18n.tr("Sources"),   file: "AppsSources.qml" }
    ]
    readonly property int index: {
        for (let i = 0; i < pages.length; ++i) if (pages[i].id === Session.appsPage) return i;
        return 0;
    }
    function badge(id) {
        if (id === "updates") return (AppsStore.updatesChecked ? AppsStore.free.length : 0) + AppUpdates.held.length;
        if (id === "downloads") return AppsStore.jobsActive;
        return 0;
    }

    // ---- the list of pages
    Rectangle {
        id: side
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: Math.min(220, parent.width * 0.28)
        color: Theme.bgAlt

        ColumnLayout {
            anchors { fill: parent; margins: 12 }
            spacing: 4

            T {
                text: I18n.tr("Apps")
                font.pixelSize: 17
                font.weight: Font.DemiBold
                Layout.margins: 6
                Layout.bottomMargin: 10
            }
            Repeater {
                model: view.pages
                Rectangle {
                    id: item
                    required property var modelData
                    required property int index
                    readonly property bool on: view.index === index && Session.appsApp === ""
                    readonly property int count: view.badge(modelData.id)
                    Layout.fillWidth: true
                    implicitHeight: 34
                    radius: Theme.radius
                    color: on ? Theme.tint(0.26) : (area.containsMouse ? Theme.line : "transparent")
                    Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
                    T {
                        anchors { left: parent.left; leftMargin: 12; right: tag.left; rightMargin: 8; verticalCenter: parent.verticalCenter }
                        text: item.modelData.title
                        color: item.on ? Theme.text : Theme.sub
                        elide: Text.ElideRight
                    }
                    AppsTag {
                        id: tag
                        visible: item.count > 0
                        anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter }
                        text: String(item.count)
                        tint: Theme.amber
                        filled: true
                    }
                    MouseArea {
                        id: area
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: { Session.appsApp = ""; Session.appsPage = item.modelData.id; }
                    }
                }
            }
            Item { Layout.fillHeight: true }
            T {
                Layout.fillWidth: true
                Layout.margins: 6
                visible: text !== ""
                text: AppsStore.statusLoaded && AppsStore.status.userns && !AppsStore.status.userns.usable ? I18n.tr("The sandbox does not work on this computer: apps cannot start.") : ""
                color: Theme.red
                font.pixelSize: 11
                wrapMode: Text.Wrap
            }
            T {
                Layout.fillWidth: true
                Layout.margins: 6
                text: AppsStore.statusLoaded ? (AppsStore.status.flatpak ?? "") : ""
                color: Theme.dim
                font.pixelSize: 10
                elide: Text.ElideRight
            }
        }
    }

    // ---- the page
    Loader {
        id: page
        anchors { left: side.right; right: parent.right; top: parent.top; bottom: parent.bottom }
        source: Session.appsApp !== "" ? "AppsAppPage.qml" : view.pages[view.index].file

        // a new page fades in and rises a little
        Connections { target: Session; function onAppsPageChanged() { pageIn.restart(); } function onAppsAppChanged() { pageIn.restart(); } }
        ParallelAnimation {
            id: pageIn
            NumberAnimation { target: page; property: "opacity"; from: 0; to: 1; duration: Theme.dur(200); easing.type: Easing.BezierSpline; easing.bezierCurve: Theme.easeOut }
            NumberAnimation { target: page; property: "anchors.topMargin"; from: 12; to: 0; duration: Theme.dur(260); easing.type: Easing.BezierSpline; easing.bezierCurve: Theme.easeOut }
        }
    }
}
