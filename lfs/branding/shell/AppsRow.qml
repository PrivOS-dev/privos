import QtQuick
import QtQuick.Layouts

// One app in a list: icon, name, one line about it, and where it stands (installed, being installed, update). A click opens its page.
Rectangle {
    id: row
    property var app: ({})                      // id, ref, name, summary, developer, icon, verified, remote
    property bool showOpen: false               // a button that starts the app (for the list of installed apps)
    readonly property var inst: AppsStore.installedMap[app.id] ?? null
    readonly property var job: AppsStore.jobStates[app.ref] ?? null
    readonly property bool active: job !== null && (job.state === "running" || job.state === "queued" || job.state === "starting" || job.state === "paused")
    readonly property string stateText: {
        if (active) {
            const verb = job.kind === "uninstall" ? I18n.tr("Removing") : job.kind === "update" ? I18n.tr("Updating") : I18n.tr("Installing");
            if (job.state === "queued") return I18n.tr("Waiting");
            if (job.state === "paused") return I18n.tr("Paused");
            return job.percent > 0 ? verb + " " + job.percent + " %" : verb;
        }
        if (AppsStore.hasUpdate(app.ref)) return I18n.tr("Update available");
        return inst ? I18n.tr("Installed") : "";
    }

    implicitHeight: 62
    radius: Theme.radius
    color: area.containsMouse ? Theme.line : "transparent"
    Behavior on color { ColorAnimation { duration: Theme.dur(100) } }

    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: Session.appsApp = row.app.id
    }

    RowLayout {
        anchors { fill: parent; leftMargin: 10; rightMargin: 14 }
        spacing: 12

        AppsIcon {
            source: row.app.icon ? row.app.icon : row.inst && row.inst.icon ? row.inst.icon : ""
            fallback: row.app.name ?? ""
            size: 40
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 1
            RowLayout {
                spacing: 8
                T { Layout.fillWidth: false; Layout.maximumWidth: row.width * 0.5; text: row.app.name ?? ""; font.weight: Font.DemiBold; elide: Text.ElideRight }
                AppsTag { visible: row.app.verified === true; text: I18n.tr("verified") }
                T { Layout.fillWidth: true; text: row.app.developer ?? ""; color: Theme.dim; font.pixelSize: 11; elide: Text.ElideRight }
            }
            T { Layout.fillWidth: true; text: row.app.summary ?? ""; color: Theme.sub; font.pixelSize: 12; elide: Text.ElideRight }
        }
        T {
            visible: row.stateText !== "" && !(row.showOpen && row.inst !== null && !row.active && !AppsStore.hasUpdate(row.app.ref))
            text: row.stateText
            color: row.active || AppsStore.hasUpdate(row.app.ref) ? Theme.amber : Theme.dim
            font.pixelSize: 12
        }
        AppsButton {
            visible: row.showOpen && row.inst !== null && !row.active
            label: I18n.tr("Open")
            onClicked: AppsStore.launch(row.app.id)
        }
        T { text: "›"; color: Theme.dim; font.pixelSize: 18 }
    }
}
