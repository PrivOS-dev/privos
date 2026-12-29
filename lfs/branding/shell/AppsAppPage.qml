import QtQuick
import QtQuick.Layouts

// The page of one app (Session.appsApp is its id): who made it, what it needs, WHAT IT MAY DO, and install / update / remove.
// What an app may do is shown before it can be installed, and for an installed app it can be narrowed here.
AppsPage {
    id: pg
    readonly property string appId: Session.appsApp
    property var entry: null                // the catalog's entry (nothing for an app that did not come from a list)
    property bool entryLoaded: false
    property var remote: null               // size, runtime: asked of the source (an app that is not installed yet)
    property string remoteError: ""
    property bool remoteBusy: false
    property var perms: null                // { own, effective, override, worst }
    property string permsError: ""
    property bool confirmRemove: false
    property bool confirmInstall: false          // "very high" apps ask a second time
    property bool deleteData: false

    readonly property var inst: AppsStore.installedMap[appId] ?? null
    readonly property string ref: inst ? inst.ref : entry ? entry.ref : ""
    readonly property string name: entry ? entry.name : inst ? inst.name : appId
    readonly property var job: ref !== "" ? (AppsStore.jobStates[ref] ?? null) : null
    readonly property bool jobActive: job !== null && (job.state === "running" || job.state === "queued" || job.state === "starting" || job.state === "paused")
    readonly property bool updatable: inst !== null && AppsStore.hasUpdate(ref)
    readonly property string runtime: remote && remote.runtime ? remote.runtime : entry ? entry.runtime : ""
    readonly property bool guest: AppsStore.status.guest === true

    // what the app may do, as rows: what it asks for (allowed or taken away by you) and what you added
    readonly property var rows: {
        if (!perms) return [];
        const out = [], seen = {};
        const eff = {};
        for (const p of perms.effective) eff[p.id + "|" + p.arg] = p;
        for (const p of perms.own) {
            const k = p.id + "|" + p.arg;
            seen[k] = true;
            out.push({ p: p, allowed: eff[k] !== undefined, added: false });
        }
        for (const p of perms.effective) if (!seen[p.id + "|" + p.arg]) out.push({ p: p, allowed: true, added: true });
        return out;
    }
    readonly property var onlyX11: perms ? perms.own.find(p => p.id === "x11" && p.mode === "only") ?? null : null      // it has no window here
    readonly property bool hasOverride: {
        if (!perms) return false;
        const o = perms.override;
        for (const k in o) {
            const v = o[k];
            if (Array.isArray(v) ? v.length > 0 : Object.keys(v).length > 0) return true;
        }
        return false;
    }

    function load() {
        entry = null; entryLoaded = false; remote = null; remoteError = ""; perms = null; permsError = ""; confirmRemove = false; confirmInstall = false;
        const mine = appId;
        AppsStore.request("app", { app: mine, lang: AppsStore.lang }, (ok, d) => {
            if (mine !== pg.appId) return;
            pg.entry = ok ? d : null;
            pg.entryLoaded = true;
            pg.more();
        });
        if (!AppsStore.installedLoaded) AppsStore.refreshInstalled();
    }
    // what only the source or the installation can say: the size and permissions of a new app, the permissions of an installed one
    function more() {
        if (!entryLoaded || !AppsStore.installedLoaded) return;
        const mine = appId;
        permsError = ""; remoteError = "";
        if (inst) {
            AppsStore.request("perms", { app: mine }, (ok, d) => { if (mine !== pg.appId) return; if (ok) pg.perms = d; else pg.permsError = d; });
        } else if (entry) {
            remoteBusy = true;
            AppsStore.request("app_remote", { remote: entry.remote, ref: entry.ref }, (ok, d) => {
                if (mine !== pg.appId) return;
                pg.remoteBusy = false;
                if (ok) { pg.remote = d; pg.perms = d.permissions; } else pg.remoteError = d;
            });
        }
    }
    function change(row, on) {
        const ov = row.p.ov;
        const name = ov[0] === "filesystem" && on && row.p.mode !== "rw" ? ov[1] + ":" + row.p.mode : ov[1];
        const c = {};
        c[ov[0]] = {};
        c[ov[0]][name] = on;
        const mine = appId;
        AppsStore.request("override", { app: mine, change: c }, (ok, d) => { if (mine !== pg.appId) return; if (ok) pg.perms = d; else pg.permsError = d; });
    }

    Component.onCompleted: load()
    onAppIdChanged: load()
    Connections {
        target: AppsStore
        function onInstalledLoadedChanged() { pg.more(); }
        function onChanged() { pg.perms = null; pg.remote = null; pg.more(); }
    }

    // ---- who it is
    RowLayout {
        Layout.fillWidth: true
        AppsButton { label: "‹  " + I18n.tr("Back"); onClicked: Session.appsApp = "" }
        Item { Layout.fillWidth: true }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 18
        AppsIcon {
            Layout.alignment: Qt.AlignTop
            size: 72
            source: pg.entry ? (pg.entry.icon_big ? pg.entry.icon_big : pg.entry.icon) : pg.inst && pg.inst.icon ? pg.inst.icon : ""
            fallback: pg.name
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 4
            T { Layout.fillWidth: true; text: pg.name; font.pixelSize: 22; font.weight: Font.DemiBold; elide: Text.ElideRight }
            T { Layout.fillWidth: true; visible: text !== ""; text: pg.entry ? pg.entry.summary : ""; color: Theme.sub; wrapMode: Text.Wrap }
            RowLayout {
                spacing: 8
                T { visible: text !== ""; text: pg.entry ? pg.entry.developer : ""; color: Theme.dim; font.pixelSize: 12 }
                AppsTag { visible: pg.entry !== null && pg.entry.verified === true; text: I18n.tr("Publisher verified"); tint: Theme.green }
                AppsTag { visible: pg.entry !== null && pg.entry.verified !== true; text: I18n.tr("Publisher not verified"); tint: Theme.amber }
                AppsTag { visible: pg.entry !== null && pg.entry.license !== ""; text: pg.entry ? pg.entry.license : "" }
                AppsTag { visible: pg.entry !== null && pg.entry.version !== ""; text: pg.entry ? pg.entry.version : "" }
            }
        }
    }

    // ---- install, open, update, remove
    RowLayout {
        Layout.fillWidth: true
        spacing: 10
        AppsButton {
            visible: !pg.inst && pg.entry !== null && !pg.jobActive && !pg.confirmInstall
            label: I18n.tr("Install")
            kind: "primary"
            enabled: pg.perms !== null && !pg.guest
            onClicked: { if (pg.perms.worst >= 3) pg.confirmInstall = true; else AppsStore.install(pg.entry); }
        }
        AppsButton { visible: pg.inst !== null && !pg.jobActive; label: I18n.tr("Open"); kind: pg.updatable ? "normal" : "primary"; onClicked: AppsStore.launch(pg.appId) }
        AppsButton { visible: pg.updatable && !pg.jobActive; label: I18n.tr("Update"); kind: "primary"; onClicked: AppsStore.update(pg.inst) }
        AppsButton { visible: pg.inst !== null && !pg.jobActive && !pg.confirmRemove; label: I18n.tr("Remove"); kind: "danger"; onClicked: pg.confirmRemove = true }
        // while it works
        ColumnLayout {
            visible: pg.jobActive
            Layout.fillWidth: true
            spacing: 4
            T {
                text: pg.job ? (pg.job.kind === "uninstall" ? I18n.tr("Removing") : pg.job.kind === "update" ? I18n.tr("Updating") : I18n.tr("Installing")) + "  " + AppsText.jobState(pg.job) : ""
                color: Theme.amber
            }
            AppsBar { Layout.fillWidth: true; value: pg.job ? pg.job.percent / 100 : 0; busy: pg.job !== null && pg.job.state === "running" && pg.job.percent === 0 }
        }
        AppsButton { visible: pg.jobActive; label: I18n.tr("Downloads"); onClicked: { Session.appsApp = ""; Session.appsPage = "downloads"; } }
        Item { Layout.fillWidth: !pg.jobActive }
    }
    Rectangle {
        visible: pg.confirmInstall && !pg.inst && !pg.jobActive
        Layout.fillWidth: true
        implicitHeight: confI.implicitHeight + 24
        radius: Theme.radius
        color: Theme.bgAlt
        border.color: Qt.rgba(Theme.red.r, Theme.red.g, Theme.red.b, 0.6)
        border.width: 1
        ColumnLayout {
            id: confI
            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 14 }
            spacing: 10
            T { Layout.fillWidth: true; text: I18n.tr("Install %1 anyway?").arg(pg.name); font.weight: Font.DemiBold }
            T { Layout.fillWidth: true; text: AppsText.levelSummary("critical"); wrapMode: Text.Wrap; color: Theme.red }
            RowLayout {
                spacing: 10
                AppsButton { label: I18n.tr("Install anyway"); kind: "danger"; onClicked: { pg.confirmInstall = false; AppsStore.install(pg.entry); } }
                AppsButton { label: I18n.tr("Cancel"); onClicked: pg.confirmInstall = false }
            }
        }
    }
    Rectangle {
        visible: pg.confirmRemove
        Layout.fillWidth: true
        implicitHeight: conf.implicitHeight + 24
        radius: Theme.radius
        color: Theme.bgAlt
        border.color: Qt.rgba(Theme.red.r, Theme.red.g, Theme.red.b, 0.6)
        border.width: 1
        ColumnLayout {
            id: conf
            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 14 }
            spacing: 10
            T { Layout.fillWidth: true; text: I18n.tr("Remove %1?").arg(pg.name); font.weight: Font.DemiBold }
            RowLayout {
                spacing: 12
                SetSwitch { checked: pg.deleteData; onToggled: value => pg.deleteData = value }
                T { Layout.fillWidth: true; text: I18n.tr("Also delete what the app saved (its settings and files in its own folder)"); wrapMode: Text.Wrap; color: Theme.sub }
            }
            RowLayout {
                spacing: 10
                AppsButton { label: I18n.tr("Remove"); kind: "danger"; onClicked: { pg.confirmRemove = false; AppsStore.uninstall(pg.inst, pg.deleteData); } }
                AppsButton { label: I18n.tr("Keep it"); onClicked: pg.confirmRemove = false }
            }
        }
    }
    AppsNote { visible: pg.onlyX11 !== null; text: pg.onlyX11 ? AppsText.perm(pg.onlyX11) + "." : ""; tint: Theme.amber }
    AppsNote { visible: pg.guest && !pg.inst; text: I18n.tr("This is a Private session: nothing can be installed here. Use your own account."); tint: Theme.amber }

    // ---- size
    T {
        Layout.fillWidth: true
        visible: !pg.inst && pg.remote !== null
        text: pg.remote ? I18n.tr("Download %1, needs %2 on disk.").arg(AppsText.size(pg.remote.download_size)).arg(AppsText.size(pg.remote.installed_size)) +
              (pg.runtime !== "" && !AppsStore.runtimeInstalled(pg.runtime) ? "  " + I18n.tr("It also needs %1, which is not installed yet and is downloaded too.").arg(pg.runtime.split("/")[0]) : "") : ""
        color: Theme.sub
        wrapMode: Text.Wrap
    }
    T {
        Layout.fillWidth: true
        visible: pg.inst !== null
        text: pg.inst ? I18n.tr("Installed: %1 on disk, from %2.").arg(AppsText.size(pg.inst.size)).arg(pg.inst.remote) : ""
        color: Theme.sub
        wrapMode: Text.Wrap
    }

    // ---- what it may do
    SetCard {
        title: I18n.tr("What this app can do")
        T {
            Layout.fillWidth: true
            visible: pg.remoteBusy
            text: I18n.tr("Asking the source what this app needs (through Tor, this can take a moment) ...")
            color: Theme.dim
            wrapMode: Text.Wrap
        }
        AppsBar { Layout.fillWidth: true; visible: pg.remoteBusy; busy: true }
        RowLayout {
            Layout.fillWidth: true
            visible: pg.remoteError !== ""
            spacing: 12
            T { Layout.fillWidth: true; text: pg.remoteError; color: Theme.red; wrapMode: Text.Wrap }
            AppsButton { label: I18n.tr("Try again"); onClicked: pg.more() }
        }
        T { Layout.fillWidth: true; visible: pg.permsError !== ""; text: pg.permsError; color: Theme.red; wrapMode: Text.Wrap }
        T {
            Layout.fillWidth: true
            visible: pg.perms !== null
            text: pg.perms ? AppsText.levelSummary(["low", "medium", "high", "critical"][pg.perms.worst]) : ""
            color: pg.perms ? AppsText.levelColor(["low", "medium", "high", "critical"][pg.perms.worst]) : Theme.text
            wrapMode: Text.Wrap
        }
        Repeater {
            model: pg.rows
            RowLayout {
                id: pr
                required property var modelData
                readonly property var p: modelData.p
                Layout.fillWidth: true
                spacing: 10
                Rectangle { Layout.alignment: Qt.AlignTop; Layout.topMargin: 5; width: 8; height: 8; radius: Theme.radius; color: AppsText.levelColor(pr.p.level); opacity: pr.modelData.allowed ? 1 : 0.35 }
                T {
                    Layout.fillWidth: true
                    text: AppsText.perm(pr.p)
                    wrapMode: Text.Wrap
                    color: pr.modelData.allowed ? Theme.text : Theme.dim
                    font.strikeout: !pr.modelData.allowed
                }
                AppsTag { visible: pr.modelData.added; text: I18n.tr("added by you") }
                AppsTag { visible: !pr.modelData.allowed; text: I18n.tr("taken away by you") }
                AppsTag { text: AppsText.levelName(pr.p.level); tint: AppsText.levelColor(pr.p.level) }
                SetSwitch {
                    visible: pg.inst !== null && pr.p.ov !== undefined && !pr.modelData.added
                    checked: pr.modelData.allowed
                    onToggled: value => pg.change(pr.modelData, value)
                }
            }
        }
        T {
            Layout.fillWidth: true
            visible: pg.perms !== null && pg.inst !== null
            text: I18n.tr("The switches take effect the next time the app starts. They can only take away what the app asked for.")
            color: Theme.dim
            font.pixelSize: 11
            wrapMode: Text.Wrap
        }
        RowLayout {
            visible: pg.hasOverride
            AppsButton {
                label: I18n.tr("Back to what the app asks for")
                onClicked: { const mine = pg.appId; AppsStore.request("override_reset", { app: mine }, (ok, d) => { if (mine === pg.appId && ok) pg.perms = d; }); }
            }
        }
        T {
            Layout.fillWidth: true
            visible: pg.perms !== null
            text: I18n.tr("This is what the app is allowed to do, not a statement that it is safe. The sandbox limits an app to this list; it is not a separate computer.")
            color: Theme.dim
            font.pixelSize: 11
            wrapMode: Text.Wrap
        }
    }

    // ---- about
    SetCard {
        visible: pg.entry !== null && pg.entry.description !== ""
        title: I18n.tr("About")
        T { Layout.fillWidth: true; text: pg.entry ? pg.entry.description : ""; wrapMode: Text.Wrap; color: Theme.sub }
    }
    SetCard {
        title: I18n.tr("Details")
        Repeater {
            model: [
                [I18n.tr("Name of the app"), pg.appId],
                [I18n.tr("Source"), pg.inst ? pg.inst.remote : pg.entry ? pg.entry.remote : ""],
                [I18n.tr("Version"), pg.inst && pg.inst.version !== "" ? pg.inst.version : pg.entry ? pg.entry.version : ""],
                [I18n.tr("Licence"), pg.entry ? pg.entry.license : ""],
                [I18n.tr("Website"), pg.entry ? pg.entry.homepage : ""],
                [I18n.tr("Publisher"), pg.entry ? pg.entry.developer : ""],
                [I18n.tr("Verified"), pg.entry && pg.entry.verified === true ? I18n.tr("yes, by the source: the publisher proved it owns %1. Nobody looked at the code.").arg(pg.entry.verified_by !== "" ? pg.entry.verified_by : I18n.tr("this name")) : I18n.tr("no")],
                [I18n.tr("Runtime"), pg.runtime]
            ].filter(r => r[1] !== "")
            RowLayout {
                id: line
                required property var modelData
                Layout.fillWidth: true
                spacing: 16
                T { Layout.preferredWidth: 140; text: line.modelData[0]; color: Theme.dim }
                T { Layout.fillWidth: true; text: line.modelData[1]; wrapMode: Text.WrapAnywhere }
            }
        }
    }
}
