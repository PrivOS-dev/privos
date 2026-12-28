pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// What the Apps window knows, and the only place that talks to its helper: one `privos-flatpak backend` process (JSON lines on
// stdin and stdout) that drives the flatpak command of the user installation. It starts when the window opens or a download is
// running and ends 45 s after the window closes and the last download is done: closing the window does not stop a download.
Singleton {
    id: root

    readonly property var command: ["privos-flatpak", "backend"]
    readonly property string lang: I18n.lang

    // ---- the helper
    property bool wanted: false
    property bool ready: false
    property string fault: ""
    property int seq: 0
    property var pending: ({})
    property var outbox: []
    property int crashes: 0

    // ---- what the pages show
    property var status: ({})                     // flatpak, bwrap, userns, installation, guest, problems
    property bool statusLoaded: false
    property var remotes: []
    property bool remotesLoaded: false
    property var catalogInfo: ({ count: 0, categories: [], have: false })
    property bool catalogLoaded: false
    property var installed: []
    property var installedMap: ({})               // application id -> entry (apps only)
    property var runtimeMap: ({})                 // "id/branch" -> entry
    property bool installedLoaded: false
    property var updates: []
    readonly property var free: updates.filter(u => !AppUpdates.waits(u.ref))          // (the others are shown with what they want, and ask one by one)
    property bool updatesChecked: false
    property bool updatesBusy: false
    property string updatesError: ""
    property real updatesAt: 0
    readonly property alias jobs: jobsModel
    property int jobsActive: 0
    property bool catalogBusy: false              // the list of apps is being loaded
    property int catalogPercent: 0
    property var jobStates: ({})                  // ref -> { state, percent } of the newest job of that ref
    readonly property bool flathubThere: remotes.some(r => r.name === "flathub")

    signal changed()                              // something was installed, removed or updated
    signal catalogChanged()

    ListModel { id: jobsModel }

    // ---------------------------------------------------------------- talking to the helper
    function ensure() {
        wanted = true;
        if (!helper.running && !restart.running && fault === "") { fault = ""; helper.running = true; }
    }

    function request(cmd, params, cb) {
        if (fault !== "" && !helper.running) { if (cb) cb(false, fault); return 0; }
        const id = ++seq;
        const line = JSON.stringify(Object.assign({}, params || {}, { id: id, cmd: cmd })) + "\n";
        if (cb) pending[id] = cb;
        ensure();
        if (ready) helper.write(line); else outbox.push(line);
        return id;
    }

    function gotLine(line) {
        let o;
        try { o = JSON.parse(line); } catch (e) { return; }
        if (o.event === "ready") {
            ready = true;
            stable.restart();
            const queued = outbox;
            outbox = [];
            for (const l of queued) helper.write(l);
            return;
        }
        if (o.event === "job") { gotJob(o.job); return; }
        if (o.id !== undefined && pending[o.id]) {
            const cb = pending[o.id];
            delete pending[o.id];
            cb(o.ok === true, o.ok === true ? o.data : String(o.error ?? ""));
        }
    }

    function gotExit() {
        ready = false;
        stable.stop();
        const dead = pending;
        pending = ({});
        outbox = [];
        const why = I18n.tr("The helper of the Apps window stopped.");
        for (const k in dead) dead[k](false, why);
        for (let i = 0; i < jobsModel.count; ++i) {
            const st = jobsModel.get(i).jstate;
            if (st === "running" || st === "starting") jobsModel.setProperty(i, "jstate", "paused");
        }
        recount();
        if (!wanted) return;
        crashes++;
        if (crashes <= 3) restart.restart();
        else fault = I18n.tr("The helper of the Apps window keeps stopping. Close the window and open it again.");
    }

    Process {
        id: helper
        command: root.command
        stdinEnabled: true
        stdout: SplitParser { onRead: line => root.gotLine(line) }
        stderr: SplitParser { onRead: line => console.log("apps helper: " + line) }
        onExited: root.gotExit()
    }
    Timer { id: restart; interval: 1500; onTriggered: if (root.wanted) helper.running = true }
    Timer { id: stable; interval: 20000; onTriggered: root.crashes = 0 }

    // the helper runs while the window is open or a download is going, and a little longer
    Timer {
        id: idle
        interval: 45000
        onTriggered: {
            if (root.jobsActive > 0 || Session.appsOpen) { idle.restart(); return; }
            root.wanted = false;
            helper.running = false;
        }
    }
    Connections {
        target: Session
        function onAppsOpenChanged() {
            if (Session.appsOpen) { idle.stop(); root.fault = ""; root.crashes = 0; root.ensure(); }
            else idle.restart();
        }
    }
    onJobsActiveChanged: if (jobsActive === 0 && !Session.appsOpen) idle.restart()

    // ---------------------------------------------------------------- what to know
    function refreshAll() { refreshStatus(); refreshRemotes(); refreshInstalled(); refreshCatalog(); }

    function refreshStatus() {
        request("status", {}, (ok, d) => { if (ok) { root.status = d; root.statusLoaded = true; } });
    }
    function refreshRemotes() {
        request("remotes", {}, (ok, d) => { if (ok) { root.remotes = d; root.remotesLoaded = true; } });
    }
    function refreshInstalled() {
        request("installed", { lang: lang }, (ok, d) => {
            if (!ok) return;
            const apps = {}, rts = {};
            for (const e of d) { if (e.kind === "app") apps[e.id] = e; else rts[e.id + "/" + e.branch] = e; }
            root.installed = d;
            root.installedMap = apps;
            root.runtimeMap = rts;
            root.installedLoaded = true;
        });
    }
    function refreshCatalog() {
        request("catalog", { lang: lang }, (ok, d) => { if (ok) { root.catalogInfo = d; root.catalogLoaded = true; root.catalogChanged(); } });
    }
    function checkUpdates() {
        if (updatesBusy) return;
        updatesBusy = true;
        updatesError = "";
        request("updates", {}, (ok, d) => {
            root.updatesBusy = false;
            if (ok) {
                root.updates = d.updates;
                root.updatesError = d.errors.join("\n");        // a source that could not be asked: the others have answered
                root.updatesChecked = true;
                root.updatesAt = Date.now() / 1000;
            } else root.updatesError = d;
        });
    }

    // ---------------------------------------------------------------- downloads
    function gotJob(j) {
        let idx = -1;
        for (let i = 0; i < jobsModel.count; ++i) if (jobsModel.get(i).jid === j.id) { idx = i; break; }
        const was = idx >= 0 ? jobsModel.get(idx).jstate : "";
        const row = { jid: j.id, kind: j.kind, title: j.title, ref: j.ref, remote: j.remote, jstate: j.state, percent: j.percent,
                      speed: j.speed, line: j.line, error: j.error, attempts: j.attempts, itemNow: j.item[0], itemAll: j.item[1] };
        if (idx >= 0) jobsModel.set(idx, row); else jobsModel.append(row);
        recount();
        if (j.ref !== "") {
            const cur = jobStates[j.ref];
            if (!cur || cur.state !== j.state || cur.percent !== j.percent) {
                const m = Object.assign({}, jobStates);
                m[j.ref] = { state: j.state, percent: j.percent, kind: j.kind };
                jobStates = m;
            }
        }
        if (j.state !== was) jobChanged(j);
    }

    function recount() {
        let n = 0, busy = false, pct = 0;
        for (let i = 0; i < jobsModel.count; ++i) {
            const j = jobsModel.get(i);
            if (j.jstate === "queued" || j.jstate === "starting" || j.jstate === "running") {
                n++;
                if (j.kind === "catalog") { busy = true; pct = Math.max(pct, j.percent); }
            }
        }
        jobsActive = n;
        catalogBusy = busy;
        catalogPercent = pct;
    }

    function notify(title, body) {
        if (Session.appsOpen) return;
        Quickshell.execDetached(["busctl", "--user", "call", "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                                 "org.freedesktop.Notifications", "Notify", "susssasa{sv}i", "PrivOS Apps", "0", "", title, body, "0", "0", "8000"]);
    }

    function jobChanged(j) {
        if (j.state === "done") {
            if (j.kind === "catalog") { refreshCatalog(); refreshRemotes(); }
            else {
                refreshInstalled();
                if (j.kind === "update") { root.updates = root.updates.filter(u => j.ref === "" ? AppUpdates.waits(u.ref) : u.ref !== j.ref); if (j.ref !== "") AppUpdates.updated(j.ref); }
                changed();
            }
            if (j.kind === "install") notify(I18n.tr("%1 is installed").arg(j.title), "");
            else if (j.kind === "update") notify(I18n.tr("Updates are installed"), j.title);
        } else if (j.state === "failed") {
            notify(I18n.tr("%1 did not work").arg(j.title), j.error);
        }
    }

    function startJob(kind, title, params, cb) {
        request("job_start", Object.assign({ kind: kind, title: title }, params || {}), (ok, d) => { if (cb) cb(ok, d); });
    }
    function control(jid, action) {
        request("job", { job: jid, action: action }, (ok, d) => {
            if (!ok || !d.removed) return;
            for (let i = 0; i < jobsModel.count; ++i) if (jobsModel.get(i).jid === jid) { jobsModel.remove(i); break; }
            root.recount();
        });
    }

    function install(app) { startJob("install", app.name, { remote: app.remote, ref: app.ref }, null); }
    function uninstall(entry, deleteData) { startJob("uninstall", entry.name, { ref: entry.ref, delete_data: deleteData === true }, null); }
    function update(entry) { startJob("update", entry.name, { refs: [entry.ref] }, null); }
    function updateAll() { if (free.length > 0) startJob("update", I18n.tr("All apps"), { refs: free.map(u => u.ref) }, null); }
    function removeUnused() { startJob("unused", I18n.tr("Unused runtimes"), {}, null); }
    function loadCatalog() {
        for (const r of remotes) startJob("catalog", I18n.tr("List of apps from %1").arg(r.name), { remote: r.name }, null);
    }

    function launch(id) {
        Beside.expect("PrivOS Apps");                      // the app comes up next to this window, not behind it
        Start.run(id, ["/usr/lib/privos/bin/flatpak", "run", id], "", false);
    }

    function hasUpdate(ref) { return updates.some(u => u.ref === ref); }
    function runtimeInstalled(runtime) {      // "org.freedesktop.Platform/x86_64/24.08" -> is it there?
        const p = runtime.split("/");
        return p.length >= 3 && runtimeMap[p[0] + "/" + p[2]] !== undefined;
    }
}
