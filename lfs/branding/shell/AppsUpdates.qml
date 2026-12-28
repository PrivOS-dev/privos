import QtQuick
import QtQuick.Layouts

// Updates: ask the sources what is new for what you installed, and install it
AppsPage {
    id: pg
    readonly property real downloadSize: { let n = 0; for (const u of AppsStore.free) n += u.download_size; return n; }

    AppsHead { text: I18n.tr("Updates") }
    RowLayout {
        Layout.fillWidth: true
        spacing: 10
        AppsButton {
            label: AppsStore.updatesBusy ? I18n.tr("Asking the sources ...") : I18n.tr("Check for updates")
            kind: AppsStore.updatesChecked && AppsStore.free.length > 0 ? "normal" : "primary"
            enabled: !AppsStore.updatesBusy && AppsStore.remotes.length > 0
            onClicked: AppsStore.checkUpdates()
        }
        AppsButton {
            visible: AppsStore.free.length > 0
            label: I18n.tr("Update all (%1)").arg(AppsStore.free.length)
            kind: "primary"
            onClicked: AppsStore.updateAll()
        }
        T {
            Layout.fillWidth: true
            text: AppsStore.updatesChecked ? I18n.tr("Last checked: %1").arg(AppsText.ago(AppsStore.updatesAt)) : ""
            color: Theme.dim
            font.pixelSize: 11
        }
    }
    AppsBar { Layout.fillWidth: true; visible: AppsStore.updatesBusy; busy: true }
    AppsNote { visible: AppsStore.updatesError !== ""; text: AppsStore.updatesError; tint: Theme.red }
    T {
        Layout.fillWidth: true
        visible: !AppsStore.updatesChecked && !AppsStore.updatesBusy && AppsStore.updatesError === ""
        text: AppsStore.remotes.length === 0 ? I18n.tr("No source is set up yet, so there is nothing to update.") : AppUpdates.on ? I18n.tr("Your apps are updated by themselves, about once a day. Here you can look right now.")
            : I18n.tr("Your apps are not updated by themselves: that is switched off (Settings > Updates). Here you can look for updates.")
        color: Theme.dim
        wrapMode: Text.Wrap
    }
    // ---- what did not come by itself, because the new version wants to do more
    Repeater {
        model: AppUpdates.held
        AppsNote {
            id: more
            required property var modelData
            readonly property var job: AppsStore.jobStates[modelData.ref] ?? null
            readonly property bool busy: job !== null && ["running", "queued", "starting", "paused"].indexOf(job.state) >= 0
            tint: Qt.rgba(Theme.amber.r, Theme.amber.g, Theme.amber.b, 0.5)
            text: I18n.tr("%1: the new version wants to do more than the one you have.").arg(modelData.name) + (modelData.more ?? []).map(p => "\n- " + AppsText.perm(p)).join("")
            buttonLabel: busy ? AppsText.jobState({ state: job.state, percent: job.percent }) : I18n.tr("Update anyway")
            buttonEnabled: !busy
            onButtonClicked: AppsStore.update(modelData)
        }
    }
    AppsNote {
        visible: AppsStore.updatesChecked && AppsStore.updates.length === 0 && AppUpdates.held.length === 0 && AppsStore.updatesError === ""
        text: I18n.tr("Everything is up to date.")
        tint: Qt.rgba(Theme.green.r, Theme.green.g, Theme.green.b, 0.5)
    }
    T {
        visible: AppsStore.free.length > 0
        text: AppsText.updatesToDownload(AppsStore.free.length, pg.downloadSize)
        color: Theme.sub
    }
    Repeater {
        model: AppsStore.free
        Rectangle {
            id: up
            required property var modelData
            readonly property var job: AppsStore.jobStates[modelData.ref] ?? null
            readonly property bool busy: job !== null && (job.state === "running" || job.state === "queued" || job.state === "starting" || job.state === "paused")
            Layout.fillWidth: true
            implicitHeight: 52
            radius: Theme.radius
            color: Theme.bgAlt
            border.color: Theme.edge
            border.width: 1
            RowLayout {
                anchors { fill: parent; leftMargin: 14; rightMargin: 14 }
                spacing: 12
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    T { Layout.fillWidth: true; text: up.modelData.name; font.weight: Font.DemiBold; elide: Text.ElideRight }
                    T { text: (up.modelData.ref.indexOf("runtime/") === 0 ? I18n.tr("runtime") + "  ·  " : "") + AppsText.size(up.modelData.download_size); color: Theme.dim; font.pixelSize: 11 }
                }
                T { visible: up.busy; text: up.job ? AppsText.jobState({ state: up.job.state, percent: up.job.percent }) : ""; color: Theme.amber }
                AppsButton { visible: !up.busy; label: I18n.tr("Update"); onClicked: AppsStore.update(up.modelData) }
            }
        }
    }
}
