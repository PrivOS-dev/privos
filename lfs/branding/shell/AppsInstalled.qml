import QtQuick
import QtQuick.Layouts

// Installed: the apps (and the runtimes they share) of your account
AppsPage {
    id: pg
    readonly property var apps: AppsStore.installed.filter(e => e.kind === "app")
    readonly property var runtimes: AppsStore.installed.filter(e => e.kind === "runtime")
    function total(list) { let n = 0; for (const e of list) n += e.size; return n; }
    function asApp(e) {
        return { id: e.id, ref: e.ref, name: e.name, summary: [e.version, AppsText.size(e.size), e.remote].filter(x => x !== "").join("  ·  "),
                 developer: "", icon: "", verified: null, remote: e.remote };
    }
    Component.onCompleted: AppsStore.refreshInstalled()

    AppsHead { text: I18n.tr("Installed") }
    T { visible: !AppsStore.installedLoaded && AppsStore.fault === ""; text: I18n.tr("Looking at what is installed ..."); color: Theme.dim }
    AppsNote { visible: AppsStore.fault !== ""; text: AppsStore.fault; tint: Theme.red }
    AppsNote {
        visible: AppsStore.installedLoaded && pg.apps.length === 0
        text: I18n.tr("No apps are installed yet. Look through Discover.")
        buttonLabel: I18n.tr("Discover")
        onButtonClicked: Session.appsPage = "discover"
    }

    SetCard {
        visible: pg.apps.length > 0
        title: AppsText.appsOnDisk(pg.apps.length, pg.total(pg.apps))
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 2
            Repeater {
                model: pg.apps
                AppsRow {
                    required property var modelData
                    Layout.fillWidth: true
                    app: pg.asApp(modelData)
                    showOpen: true
                }
            }
        }
    }

    SetCard {
        visible: pg.runtimes.length > 0
        title: I18n.tr("Runtimes and libraries")
        hint: I18n.tr("Parts that apps share, so that each app does not bring its own copy. When you remove an app they stay; remove the ones no app needs any more here.")
        Repeater {
            model: pg.runtimes
            RowLayout {
                id: rt
                required property var modelData
                Layout.fillWidth: true
                spacing: 12
                T { Layout.fillWidth: true; text: rt.modelData.name + "  " + rt.modelData.branch; elide: Text.ElideRight }
                T { text: AppsText.size(rt.modelData.size); color: Theme.dim }
            }
        }
        SetRow {
            title: I18n.tr("Runtimes no app needs")
            hint: I18n.tr("Removes them and frees the space.")
            AppsButton { label: I18n.tr("Remove unused"); onClicked: AppsStore.removeUnused() }
        }
    }
}
