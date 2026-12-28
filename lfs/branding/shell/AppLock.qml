pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland
import Quickshell.Services.Pam
import "applock.js" as Rules

// App lock: apps that open only with a PIN (Settings > Privacy and security, the switches in Settings > Apps). It is for somebody who sits down at
// your desk for a moment. Whoever knows computers and has your open session gets past it: the files of an app are not encrypted by this.
//
// A locked app cannot be started from the desktop without the PIN; if it runs, its windows are on a hidden workspace (applock.lua, inside the window
// manager: they are never drawn), and its notifications and the title of its music say nothing. It is locked after a while without use, when its last
// window is closed, and with the screen. The password of the account works instead of the PIN. Not in the Private session: the guest has no password.
Singleton {
    id: root

    readonly property var ids: Prefs.get("lockedApps", [])          // the list
    readonly property real minutes: Prefs.get("appLockAfter", 5)    // 0: only with the screen
    property bool hasPin: false
    readonly property bool active: !Role.priv && hasPin && ids.length > 0

    property var open: ({})                  // the ones that are open now: id -> when it was used last
    property var windows: ({})               // id -> how many windows it has (open or hidden)
    property var empty: ({})                 // id -> since when it has none
    property string using: ""

    function isLocked(id) { return active && ids.indexOf(id) >= 0 && open[id] === undefined; }
    readonly property var hiding: ids.filter(id => root.isLocked(id) && root.windows[id] > 0)      // locked ones that run: the bar shows them

    // the locked app that a notification or a player belongs to, or "": by the name of its launcher entry, or what it calls itself
    function lockedOne(entry, name) {
        if (!active) return "";
        const said = [entry, name].filter(w => w).map(w => w.toLowerCase().replace(/\.desktop$/, ""));
        return ids.find(id => isLocked(id) && [...Rules.classes(id, entryOf(id)?.startupClass ?? ""), nameOf(id).toLowerCase()].some(c => said.indexOf(c) >= 0)) ?? "";
    }

    // (not byId(): what asks this would not notice when the list of apps is read a moment later)
    function entryOf(id) { return DesktopEntries.applications.values.find(a => a.id === id) ?? null; }
    function nameOf(id) { return id === "privos-files" ? I18n.tr("Files") : entryOf(id)?.name ?? id; }
    function iconOf(id) { return Quickshell.iconPath(entryOf(id)?.icon ?? "", "application-x-executable"); }

    // ---- the window manager, one word after the other
    property var words: []
    function tell(lua) { root.words = [...root.words, lua]; next(); }
    function next() {
        if (talk.running || root.words.length === 0) return;
        talk.command = [HyprConf.hyprctl, "eval", 'dofile("/usr/share/privos/applock.lua"); ' + root.words[0]];
        root.words = root.words.slice(1);
        talk.running = true;
    }
    Process { id: talk; onExited: root.next() }
    function push(after) {
        if (Role.priv) return;
        tell(Rules.command(root.active ? root.ids : [], root.open, id => root.entryOf(id)?.startupClass ?? "") + (after ?? ""));
    }
    onActiveChanged: push(active ? "" : "; privos_applock.show()")
    onIdsChanged: push(active ? "" : "; privos_applock.show()")
    Component.onCompleted: pinFile.reload()

    Connections {
        target: Hyprland
        function onRawEvent(event) {
            if (event.name === "configreloaded") { if (root.active) root.push(); return; }  // (its memory is empty after that)
            if (event.name !== "custom" || !event.data.startsWith("applock ")) return;
            const words = event.data.split(" ");
            if (words[1] === "windows") {
                root.told = Rules.counts(event.data.substring(8));
                root.count();
            } else if (words[1] === "use") {
                root.used();
                root.using = words[2] === "-" ? "" : words[2];
                root.used();
            } else if (words[1] === "ask" && words[2] && root.isLocked(words[2])) {
                root.ask(words[2], null);
            }
        }
    }

    // ---- time
    property var told: ({})                  // the window manager's last count
    function count() {                       // (the windows of Files belong to the shell itself)
        const files = (Session.filesOpen ? 1 : 0) + Session.choosing + (Vault.quiet || Session.typeOpen ? 1 : 0);
        const w = Object.assign({}, root.told, files > 0 ? { "privos-files": files } : {});
        root.empty = Rules.empties(root.open, root.windows, w, root.empty, Date.now());
        root.windows = w;
    }
    function used() {
        if (root.open[root.using] === undefined) return;
        const o = Object.assign({}, root.open);
        o[root.using] = Date.now();
        root.open = o;
    }
    function lock(which) {
        if (Session.filesOpen && Session.filesBusy) which = which.filter(id => id !== "privos-files");      // (a copy that runs is not cut off)
        if (which.length === 0) return;
        const o = Object.assign({}, root.open);
        for (const id of which) delete o[id];
        root.open = o;
        if (which.indexOf("privos-files") >= 0) Session.filesOpen = false;
        push();
    }
    function lockAll() { root.dismiss(); root.trustedUntil = 0; lock(Object.keys(root.open)); }

    Timer {
        interval: 5000
        repeat: true
        running: root.active && Object.keys(root.open).length > 0
        onTriggered: {
            const files = ["PrivOS Files", "PrivOS Choose"].indexOf(Hyprland.activeToplevel?.title ?? "") >= 0;
            if (files) root.using = "privos-files"; else if (root.using === "privos-files") root.using = "";
            if (!away.isIdle) root.used();
            root.lock(Rules.due(root.open, away.isIdle ? "" : root.using, root.windows, root.empty, root.minutes, Date.now()));
        }
    }
    // nobody at the computer: an app in front is not "used" any more (a video that plays counts as use)
    IdleMonitor { id: away; enabled: root.active; timeout: 30; respectInhibitors: true }

    Connections {
        target: Session
        function onLockedChanged() { if (Session.locked) root.lockAll(); }
        // the windows of Files belong to the shell itself
        function onChoosingChanged() { root.count(); }
        function onTypeOpenChanged() { root.count(); }
        function onFilesOpenChanged() {
            if (Session.filesOpen && root.isLocked("privos-files")) {
                const start = Session.filesStart, page = Session.vaultPage;
                Session.vaultPage = "";
                Session.filesOpen = false;
                root.ask("privos-files", () => { Session.filesStart = start; Session.vaultPage = page; Session.filesOpen = true; });
            } else root.count();
        }
    }
    Connections { target: Vault; function onQuietChanged() { root.count(); } }

    // ---- the question (AppLockPrompt.qml shows it)
    property string asking: ""               // the app, "settings" for the settings of the lock, or ""
    property var then: null                  // what to do when the answer is right
    property bool withPassword: false        // the password of the account instead of the PIN
    property bool busy: false
    property int fails: 0
    property real waitUntil: 0
    property real now: 0
    readonly property int left: Math.max(0, Math.ceil((waitUntil - now) / 1000))
    signal wrong()

    // something that needs the PIN itself: the settings of the lock. After a right answer it is not asked again for two minutes
    property real trustedUntil: 0
    property string wanted: ""               // an app that should be locked as soon as there is a PIN (Settings > Apps)
    function trust(then) {
        if (!root.hasPin || Date.now() < root.trustedUntil) { then(); return; }
        root.ask("settings", () => { root.trustedUntil = Date.now() + 120000; then(); });
    }

    function ask(id, then) {
        if (Session.locked) return;
        root.then = then;
        root.withPassword = false;
        root.asking = id;
    }
    function dismiss() { root.asking = ""; root.then = null; }

    function answer(text) {
        if (root.busy || root.left > 0 || text === "") return;
        root.busy = true;
        if (root.withPassword) { pam.secret = text; pam.start(); }
        else { pin.secret = text; pin.command = ["privos-pin", "check"]; pin.running = true; }
    }
    function result(ok) {
        root.busy = false;
        if (!ok) {
            root.fails += 1;
            root.now = Date.now();
            root.waitUntil = root.now + Rules.pause(root.fails) * 1000;
            root.wrong();
            return;
        }
        root.fails = 0;
        const id = root.asking, next = root.then;
        root.dismiss();
        if (id !== "settings" && id !== "") {
            const o = Object.assign({}, root.open);
            o[id] = Date.now();
            root.open = o;
            root.push('; privos_applock.show("' + Rules.clean(id) + '")');
        }
        if (next) next();
    }

    Timer { interval: 500; repeat: true; running: root.asking !== "" && root.waitUntil > root.now; onTriggered: root.now = Date.now() }

    Process {
        id: pin
        property string secret: ""
        stdinEnabled: true
        onStarted: { write(secret + "\n"); secret = ""; }
        onExited: code => root.result(code === 0)
    }
    PamContext {
        id: pam
        property string secret: ""
        config: "privos-lock"
        configDirectory: Quickshell.shellPath("pam")
        onResponseRequiredChanged: if (responseRequired) { respond(secret); secret = ""; }
        onCompleted: result => root.result(result === PamResult.Success)
    }

    // ---- the PIN itself
    function setPin(text, done) { change.done = done; change.secret = text; change.command = ["privos-pin", "set"]; change.running = true; }
    function removePin() { change.done = null; change.secret = ""; change.command = ["privos-pin", "remove"]; change.running = true; }
    Process {
        id: change
        property string secret: ""
        property var done: null
        stdinEnabled: true
        onStarted: { write(secret + "\n"); secret = ""; }
        onExited: code => { pinFile.reload(); if (done) done(code === 0); }
    }
    FileView {
        id: pinFile
        path: Prefs.dir + "/app-pin"
        printErrors: false                  // no PIN is normal
        watchChanges: true
        onFileChanged: reload()
        onLoaded: root.hasPin = true
        onLoadFailed: root.hasPin = false
    }

    IpcHandler {
        target: "applock"
        function lock(): void { root.lockAll(); }
        function ask(id: string): void { if (root.isLocked(id)) root.ask(id, null); }
        function state(): string { return JSON.stringify({ active: root.active, pin: root.hasPin, ids: root.ids, open: Object.keys(root.open), windows: root.windows, using: root.using, asking: root.asking }); }
    }
}
