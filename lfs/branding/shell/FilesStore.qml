import QtQuick
import Quickshell
import Quickshell.Io

// What a Files window knows, and the only place that talks to its helper: one `privos-files backend` process (JSON lines on stdin and
// stdout). The helper does everything that touches files and is the only process that ever holds the key of the vault; this file never
// sees a key. The helper starts when the window opens and ends when it closes (or when the vault is locked), so closing the window,
// locking the screen or waiting too long locks the vault. A card that types a login needs the vault without the window: enter() and leave();
// then the vault stays open until nobody has used it for a while.
// A second kind of window asks which file an app may have (`pick`, see Portal.qml): it has a store and a helper of its own, and no vault.
Scope {
    id: root

    readonly property var command: ["privos-files", "backend"]

    // ---- the helper
    property bool shown: false                   // its window is open
    property int guests: 0                       // cards that use the vault without the window (VaultCards.qml)
    property bool wanted: false
    property bool ready: false
    property string fault: ""
    property int seq: 0
    property var pending: ({})
    property var outbox: []                      // { id, line }: what the helper gets as soon as there is one
    property int crashes: 0
    property bool expectExit: false

    // ---- choosing for an app (portal.js makes this): { mode: "open", "folder", "save" or "files", many, filters: [{ name, rules }], name, names, start, ... }
    property var pick: null
    property int pickFilter: pick?.filter ?? 0
    property string pickName: pick?.name ?? ""   // the name to save as
    property var pickChosen: pick?.chosen ?? ({})      // what else the app asks: {id: value}
    function choose(id, value) { const c = Object.assign({}, pickChosen); c[id] = value; pickChosen = c; }
    signal picked(var paths)

    // ---- places
    property string home: ""
    property var folders: []
    property var devices: []
    property bool library: true
    property string vaultState: "unknown"        // unknown, none (no vault yet), locked, open
    property string vaultPath: ""
    property bool working: false                 // an unlock or a make-the-vault is under way
    property string lockError: ""
    property string recoveryKey: ""              // of a vault that was just made: shown once, then gone

    // ---- where we are
    property string area: "open"                 // "open" or "vault"
    property string path: ""
    property string page: ""                     // a page of the vault instead of its files: logins, codes or notes (VaultLogins.qml ...; the lists are in Vault.qml)
    property var entries: []                     // what the helper listed
    property bool loaded: false
    property bool listing: false
    property string listError: ""
    property bool truncated: false
    property var history: []
    property int histPos: -1
    property bool showHidden: false
    property string sortKey: "name"              // name, size or date
    property bool sortAsc: true
    property string query: ""
    property var results: null                   // null: a folder is shown; else what a search found
    property bool searching: false
    property var selected: []                    // full paths
    property int anchor: -1
    property var preview: null
    property string selectAfter: ""              // a path to select when the next listing arrives
    property var clip: ({ items: [], move: false })
    property var job: null                       // a copy or move that runs: { id, move, files, bytes, total_files, total_bytes, name }
    property string notice: ""
    property string noticeTone: ""               // "", "good" or "bad"
    property var dialog: ({ kind: "" })

    readonly property bool vaultOpen: vaultState === "open"
    readonly property bool lockPage: area === "vault" && (!vaultOpen || recoveryKey !== "")      // the page with the password (or the new recovery key)
    readonly property var rows: build(results !== null ? results : entries.map(e => Object.assign({}, e, { path: join(path, e.name) })), results !== null)
    readonly property var selectedSet: { const m = ({}); for (const s of selected) m[s] = true; return m; }
    readonly property var selectedRows: rows.filter(r => selectedSet[r.path] === true)

    signal focusSearch()
    signal pageRefresh()
    signal leaving()                             // the vault is about to be locked: the last moment to save a note

    // ---------------------------------------------------------------- small helpers
    function join(dir, name) { return dir === "/" ? "/" + name : dir + "/" + name; }
    function parentOf(p) { const i = p.lastIndexOf("/"); return i <= 0 ? "/" : p.substring(0, i); }
    function baseOf(p) { return p.substring(p.lastIndexOf("/") + 1); }
    function fileUrl(p) { return "file://" + p.split("/").map(encodeURIComponent).join("/"); }
    function tilde(p) { return home !== "" && (p === home || p.indexOf(home + "/") === 0) ? "~" + p.substring(home.length) : p; }

    function natCmp(a, b) {
        const ra = a.toLowerCase().match(/(\d+|\D+)/g) || [], rb = b.toLowerCase().match(/(\d+|\D+)/g) || [];
        for (let i = 0; i < Math.min(ra.length, rb.length); ++i) {
            const x = ra[i], y = rb[i];
            if (x === y) continue;
            if (/^\d/.test(x) && /^\d/.test(y)) { const d = parseInt(x, 10) - parseInt(y, 10); if (d !== 0) return d; }
            return x < y ? -1 : 1;
        }
        return ra.length - rb.length;
    }

    function build(list, fromSearch) {
        const out = list.filter(e => showHidden || fromSearch || e.name.charAt(0) !== ".");
        const k = sortKey, dir = sortAsc ? 1 : -1;
        out.sort((a, b) => {
            if (!fromSearch) {
                const da = a.kind === "dir" ? 0 : 1, db = b.kind === "dir" ? 0 : 1;
                if (da !== db) return da - db;
            }
            let c = 0;
            if (k === "size") c = a.size - b.size;
            else if (k === "date") c = a.mtime - b.mtime;
            if (c === 0) c = natCmp(a.name, b.name);
            return c * dir;
        });
        return out;
    }

    function notify(text, tone) {
        notice = text;
        noticeTone = tone ?? "";
        noticeTimer.restart();
    }

    // ---------------------------------------------------------------- talking to the helper
    function ensure() {
        wanted = true;
        if (!helper.running && !restart.running && fault === "") helper.running = true;
    }

    // (byItself: nobody did this, so it does not keep the vault open)
    function request(cmd, params, cb, byItself) {
        if (fault !== "" && !helper.running) { if (cb) cb(false, { code: "exited", error: fault }); return 0; }
        const id = ++seq;
        const line = JSON.stringify(Object.assign({}, params || {}, { id: id, cmd: cmd })) + "\n";
        if (cb) pending[id] = cb;
        if (!byItself) touch();
        ensure();
        if (ready && !expectExit) helper.write(line); else outbox.push({ id: id, line: line });       // (one that is on its way out gets nothing new)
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
            for (const q of queued) helper.write(q.line);
            return;
        }
        if (o.event === "progress") {
            if (job !== null && o.job === job.id)
                job = Object.assign({}, job, { files: o.files, bytes: o.bytes, total_files: o.total_files, total_bytes: o.total_bytes, name: o.name });
            return;
        }
        if (o.id !== undefined && pending[o.id]) {
            const cb = pending[o.id];
            delete pending[o.id];
            cb(o.ok === true, o.ok === true ? o.data : { code: String(o.code ?? ""), error: String(o.error ?? "") });
        }
    }

    function gotExit() {
        const planned = expectExit;
        expectExit = false;
        ready = false;
        stable.stop();
        closing.stop();
        const dead = pending, later = ({});
        for (const q of outbox) if (dead[q.id]) { later[q.id] = dead[q.id]; delete dead[q.id]; }       // what it never got: the next one does
        pending = later;
        for (const k in dead) dead[k](false, { code: "exited", error: "" });
        if (vaultState === "open") {                      // the key left with the process
            vaultState = "locked";
            wipeVault();
            if (!planned) notify(I18n.tr("The helper of the Files window stopped, so the vault was locked."), "bad");
        }
        job = null;
        if (!wanted) return;
        if (planned && outbox.length > 0) { helper.running = true; return; }
        if (!planned) {
            crashes++;
            if (crashes > 3) {
                fault = I18n.tr("The helper of the Files window keeps stopping. Close the window and open it again.");
                pending = ({});
                outbox = [];
                for (const k in later) later[k](false, { code: "exited", error: fault });
                return;
            }
        }
        restart.restart();
    }

    Process {
        id: helper
        command: root.command
        stdinEnabled: true
        stdout: SplitParser { onRead: line => root.gotLine(line) }
        stderr: SplitParser { onRead: line => console.log("files helper: " + line) }
        onExited: root.gotExit()
    }
    Timer { id: restart; interval: 800; onTriggered: if (root.wanted) helper.running = true }
    Timer { id: stable; interval: 20000; onTriggered: root.crashes = 0 }
    Timer { id: closing; interval: 3000; onTriggered: helper.running = false }
    Timer { id: noticeTimer; interval: 7000; onTriggered: { root.notice = ""; root.noticeTone = ""; } }

    // ---------------------------------------------------------------- the window opens and closes
    // (the window itself calls begin() when it is made: this singleton may not exist yet when Session.filesOpen turns true)
    Connections {
        target: Session
        enabled: root.pick === null
        function onFilesOpenChanged() { if (!Session.filesOpen) root.finish(); }
        function onLockedChanged() { if (Session.locked) root.lockVault(I18n.tr("The screen was locked, so the vault was locked.")); }
    }

    function begin() {
        shown = true;
        crashes = 0;
        fault = "";
        resetView();
        const start = pick !== null ? pick.start ?? "" : Session.filesStart, first = pick !== null ? "" : Session.vaultPage;
        if (pick === null) { Session.filesStart = ""; Session.vaultPage = ""; }
        hello((ok, d) => {
            if (!ok) return;
            refreshPlaces();
            if (first !== "") goPage(first);
            else showPath(start);
        });
    }
    function hello(done) {
        request("hello", {}, (ok, d) => {
            if (ok) {
                home = d.home;
                library = d.library;
                vaultState = d.vault.state;
                vaultPath = d.vault.path;
            }
            if (done) done(ok, d);
        });
    }

    function finish() {
        shown = false;
        if (vaultState === "open") leaving();
        wanted = false;
        outbox = [];
        if (helper.running && !expectExit) {
            helper.write(JSON.stringify({ id: ++seq, cmd: "shutdown" }) + "\n");       // cancels what runs, closes the vault, wipes the plain copies
            expectExit = true;
            closing.restart();
        }
        idleLock.stop();
        resetView();
        vaultState = "unknown";
    }

    // ---- a card uses the vault without the window
    function enter(done) {
        guests++;
        if (!helper.running) { crashes = 0; fault = ""; }
        hello(done);
    }
    function leave() {
        guests = Math.max(0, guests - 1);
        if (!shown && guests === 0 && vaultState !== "open") finish();
    }

    function resetView() {
        entries = []; loaded = false; listing = false; listError = ""; truncated = false; history = []; histPos = -1; query = "";
        results = null; searching = false; selected = []; anchor = -1; preview = null; selectAfter = ""; clip = ({ items: [], move: false });
        job = null; notice = ""; dialog = ({ kind: "" }); lockError = ""; recoveryKey = ""; working = false;
        area = "open"; path = ""; page = "";
    }

    function wipeVault() {
        clip = ({ items: clip.items.filter(i => i.area !== "vault"), move: clip.move });
        if (area === "vault") { entries = []; loaded = false; results = null; selected = []; preview = null; anchor = -1; }
        dialog = ({ kind: "" });
        job = null;
        recoveryKey = "";
    }

    function showPath(p) {
        if (p === "") { go("open", home); return; }
        request("stat", { area: "open", path: p }, (ok, d) => {
            if (!ok) { go("open", home); if (pick === null) notify(FilesText.error(d), "bad"); return; }
            if (d.entry.kind === "dir") go("open", d.path);
            else { selectAfter = d.path; go("open", parentOf(d.path)); }
        });
    }

    function refreshPlaces() {
        request("places", {}, (ok, d) => {
            if (!ok) return;
            home = d.home; folders = d.folders; vaultState = d.vault.state; vaultPath = d.vault.path;
        });
        request("devices", {}, (ok, d) => { if (ok) devices = d.devices; });
    }

    // ---------------------------------------------------------------- the vault
    function unlock(secret, isRecoveryKey) {
        if (working || secret === "") return;
        working = true;
        lockError = "";
        request("unlock", isRecoveryKey ? { recovery_key: secret } : { password: secret }, (ok, d) => {
            working = false;
            if (!ok) { lockError = FilesText.error(d); return; }
            vaultState = "open";
            idleLock.restart();
            if (d.warnings && d.warnings.length > 0) notify(d.warnings.join(" "), "bad");
            if (area === "vault") refresh();
        });
    }

    function createVault(password, withRecoveryKey) {
        if (working) return;
        working = true;
        lockError = "";
        request("create", { password: password, recovery: withRecoveryKey }, (ok, d) => {
            working = false;
            if (!ok) { lockError = FilesText.error(d); return; }
            vaultState = "open";
            recoveryKey = d.recovery_key ?? "";
            idleLock.restart();
            if (area === "vault") refresh();
        });
    }

    function lockVault(why) {
        if (vaultState !== "open") return;
        leaving();
        request("lock", {}, () => {});
        expectExit = true;
        vaultState = "locked";            // at once: nothing of the vault stays on the screen
        wipeVault();
        idleLock.stop();
        if (why) notify(why, "");
        closing.restart();
        if (!shown && guests === 0) wanted = false;
    }

    function touch() { if (vaultState === "open") idleLock.restart(); }

    Timer {
        id: idleLock
        interval: Math.max(1, Number(Prefs.get("filesAutolock", 10))) * 60000
        onTriggered: {
            if (root.job !== null || root.recoveryKey !== "") { idleLock.restart(); return; }       // a copy that runs, or a new recovery key that is still being written down
            root.lockVault(I18n.tr("Nothing was done for a while, so the vault was locked."));
        }
    }

    // ---------------------------------------------------------------- going places
    function go(a, p, push, select, pg) {
        if (push !== false) {
            const h = history.slice(0, histPos + 1);
            h.push({ area: a, path: p, page: pg ?? "" });
            history = h;
            histPos = h.length - 1;
        }
        stopSearch();
        area = a;
        path = p;
        page = pg ?? "";
        selected = [];
        anchor = -1;
        preview = null;
        results = null;
        searching = false;
        query = "";
        entries = [];
        loaded = false;
        listError = "";
        truncated = false;
        if (select) selectAfter = select;
        if (a === "vault" && vaultState !== "open") return;
        refresh();
    }

    function goVault() { go("vault", "/"); }
    function goPage(pg) { go("vault", "/", true, "", pg === "files" ? "" : pg); }
    function up() { if (page !== "") goVault(); else if (path !== "/" && path !== "") go(area, parentOf(path)); }
    function canBack() { return histPos > 0; }
    function canForward() { return histPos >= 0 && histPos < history.length - 1; }
    function visit(n) { histPos = n; go(history[n].area, history[n].path, false, "", history[n].page); }
    function back() { if (canBack()) visit(histPos - 1); }
    function forward() { if (canForward()) visit(histPos + 1); }

    function refresh() {
        if (area === "vault" && vaultState !== "open") return;
        if (page !== "") { pageRefresh(); return; }
        listing = true;
        listError = "";
        const a = area, p = path;
        request("list", Object.assign({ area: a, path: p }, rules()), (ok, d) => {
            if (a !== area || p !== path) return;           // we have moved on
            listing = false;
            if (!ok) {
                entries = []; loaded = false;
                if (d.code === "locked") { vaultState = "locked"; return; }
                listError = FilesText.error(d);
                return;
            }
            entries = d.entries;
            path = d.path;
            truncated = d.truncated;
            loaded = true;
            if (selectAfter !== "") {
                if (entries.some(e => join(path, e.name) === selectAfter)) selected = [selectAfter];
                selectAfter = "";
            } else {
                selected = selected.filter(s => entries.some(e => join(path, e.name) === s));      // what was selected and is still there
            }
        });
    }

    function open(row) {
        if (row.kind === "dir") {
            go(row.dirArea ?? area, row.path);
        } else if (pick !== null) {
            selected = [row.path];
            pickSubmit();
        } else if (row.kind === "file") {
            Beside.expect("PrivOS Files");                 // its window comes up next to this one, not behind it
            request("open", { area: area, path: row.path }, (ok, d) => {
                if (!ok) { Beside.forget(); notify(FilesText.error(d), "bad"); }
                else if (d.plain_copy) notify(I18n.tr("Opened a plain copy: changes to it do not reach the vault. It stays in memory until the vault is locked.")
                                             + (d.traces ? " " + I18n.tr("The program may remember its name.") : ""), "");
            });
        }
    }

    function showRow(row) {                 // from a search result: go to its folder and select it
        go(area, row.dir, true, row.path);
    }

    // ---------------------------------------------------------------- selecting
    function clickRow(index, mods) {
        const r = rows[index];
        if (!r) return;
        touch();
        if (pick !== null && !pick.many) mods = 0;             // (the app takes one)
        if (mods & Qt.ControlModifier) {
            selected = selected.indexOf(r.path) >= 0 ? selected.filter(s => s !== r.path) : selected.concat([r.path]);
            anchor = index;
        } else if ((mods & Qt.ShiftModifier) && anchor >= 0) {
            const lo = Math.min(anchor, index), hi = Math.max(anchor, index);
            selected = rows.slice(lo, hi + 1).map(x => x.path);
        } else {
            selected = [r.path];
            anchor = index;
        }
    }
    function selectAll() { if (pick === null || pick.many) selected = rows.map(r => r.path); }
    function clearSelection() { selected = []; anchor = -1; }
    function moveSelection(delta, extend) {
        if (rows.length === 0) return;
        let i = anchor < 0 ? (delta > 0 ? -1 : rows.length) : anchor;
        i = Math.max(0, Math.min(rows.length - 1, i + delta));
        clickRow(i, extend ? Qt.ShiftModifier : 0);
    }

    onSelectedChanged: previewTimer.restart()
    Timer {
        id: previewTimer
        interval: 160
        onTriggered: root.loadPreview()
    }
    function loadPreview() {
        const sel = selectedRows;
        if (sel.length !== 1 || sel[0].kind !== "file" || (area === "vault" && !vaultOpen)) { preview = null; return; }
        const r = sel[0], a = area;
        request("preview", { area: a, path: r.path }, (ok, d) => {
            const now = selectedRows;
            if (now.length !== 1 || now[0].path !== r.path) return;            // another file was chosen meanwhile
            preview = ok ? Object.assign({}, d, { name: r.name, path_of: r.path, row: r }) : { kind: "error", text: FilesText.error(d), name: r.name, row: r };
        });
    }

    // ---------------------------------------------------------------- sorting, hidden files, search
    function sortBy(k) {
        if (sortKey === k) sortAsc = !sortAsc; else { sortKey = k; sortAsc = true; }
    }

    property int searchId: 0
    function stopSearch() {
        if (searchId !== 0) { request("cancel", { target: searchId }, () => {}); searchId = 0; }
    }
    function search(q) {
        stopSearch();
        query = q;
        if (page !== "" || q.trim() === "") { results = null; searching = false; return; }       // (a page looks for it itself)
        if (area === "vault" && !vaultOpen) return;
        searching = true;
        const a = area, p = path;
        searchId = request("search", Object.assign({ area: a, path: p, query: q.trim(), limit: 300 }, rules()), (ok, d) => {
            if (q !== query || a !== area) return;
            searching = false;
            searchId = 0;
            if (!ok) { if (d.code !== "cancelled") notify(FilesText.error(d), "bad"); return; }
            results = d.results.map(e => Object.assign({}, e, { dirArea: a }));
            selected = [];
            if (d.truncated) notify(I18n.tr("Only the first results are shown. Search in a smaller folder to see the rest."), "");
        });
    }
    function clearSearch() { stopSearch(); query = ""; results = null; searching = false; }

    // ---------------------------------------------------------------- changing things
    function items() { return selectedRows.map(r => ({ area: area, path: r.path })); }

    function copySelected(move) {
        const it = items();
        if (it.length === 0) return;
        clip = ({ items: it, move: move });
        notify(move ? I18n.tr("%1 item(s) cut. Open the place where they go and paste.").arg(it.length)
                    : I18n.tr("%1 item(s) copied. Open the place where they go and paste.").arg(it.length), "");
    }

    function paste() {
        if (clip.items.length === 0 || lockPage || results !== null || job !== null) return;
        askTransfer(clip.items, { area: area, path: path }, clip.move);
    }

    function askTransfer(its, dest, move) {
        const leaving = dest.area === "open" && its.some(i => i.area === "vault");
        if (leaving) {
            dialog = ({ kind: "leave", title: move ? I18n.tr("Move out of the vault?") : I18n.tr("Copy out of the vault?"),
                        text: I18n.tr("What leaves the vault is NOT encrypted any more. Anybody who can read the place it goes to can read it."),
                        ok: move ? I18n.tr("Move out") : I18n.tr("Copy out"), items: its, dest: dest, move: move });
        } else {
            doTransfer(its, dest, move);
        }
    }

    function doTransfer(its, dest, move) {
        dialog = ({ kind: "" });
        const into = dest.area === "vault" && its.some(i => i.area === "open");
        job = { id: 0, move: move, files: 0, bytes: 0, total_files: 0, total_bytes: 0, name: "" };
        const id = request("transfer", { items: its, dest: dest, move: move }, (ok, d) => {
            job = null;
            if (!ok) { notify(FilesText.error(d), "bad"); return; }
            const bad = d.errors.length + d.skipped.length;
            let text = move ? I18n.tr("Moved %1 file(s).").arg(d.files) : I18n.tr("Copied %1 file(s).").arg(d.files);
            if (d.cancelled) text = I18n.tr("Cancelled. %1 file(s) were done.").arg(d.files);
            if (bad > 0) text += " " + I18n.tr("%1 could not be done: %2").arg(bad).arg(d.errors.length > 0 ? FilesText.error(d.errors[0]) : d.skipped[0].reason);
            else if (move && into && !d.cancelled) text += " " + I18n.tr("The originals were deleted the normal way: traces of them may stay on the disk.");
            notify(text, bad > 0 || d.cancelled ? "bad" : "good");
            if (move) clip = ({ items: [], move: false });
            if (dest.area === area && dest.path === path) {
                if (d.names.length > 0) selectAfter = join(path, d.names[0]);
            }
            refresh();
        });
        if (job !== null) job = Object.assign({}, job, { id: id });
    }

    function cancelJob() { if (job !== null) request("cancel", { target: job.id }, () => {}); }

    function askNewFolder() { if (!lockPage && page === "" && results === null) dialog = ({ kind: "mkdir", title: I18n.tr("New folder"), value: I18n.tr("New folder"), ok: I18n.tr("Create"), error: "" }); }
    function askRename() {
        const sel = selectedRows;
        if (sel.length === 1 && !lockPage) dialog = ({ kind: "rename", title: I18n.tr("Rename"), value: sel[0].name, ok: I18n.tr("Rename"), error: "", path: sel[0].path });
    }
    function askDelete() {
        const sel = selectedRows;
        if (sel.length === 0 || lockPage) return;
        dialog = ({ kind: "delete", title: sel.length === 1 ? I18n.tr("Delete “%1”?").arg(sel[0].name) : I18n.tr("Delete %1 items?").arg(sel.length),
                    text: I18n.tr("This cannot be undone. There is no trash: the items are gone."), ok: I18n.tr("Delete"), danger: true });
    }

    function submitDialog(value) {
        const d = dialog;
        if (d.kind === "mkdir") {
            request("mkdir", { area: area, path: path, name: value }, (ok, r) => {
                if (!ok) { dialog = Object.assign({}, dialog, { error: FilesText.error(r) }); return; }
                dialog = ({ kind: "" });
                selectAfter = join(path, r.name);
                refresh();
            });
        } else if (d.kind === "rename") {
            request("rename", { area: area, path: d.path, name: value }, (ok, r) => {
                if (!ok) { dialog = Object.assign({}, dialog, { error: FilesText.error(r) }); return; }
                dialog = ({ kind: "" });
                if (results !== null) { clearSearch(); }
                selectAfter = join(parentOf(d.path), r.name);
                if (parentOf(d.path) !== path) go(area, parentOf(d.path), true, selectAfter); else refresh();
            });
        } else if (d.kind === "delete") {
            const paths = selectedRows.map(r => r.path);
            dialog = ({ kind: "" });
            request("delete", { area: area, paths: paths }, (ok, r) => {
                if (!ok) { notify(FilesText.error(r), "bad"); return; }
                if (r.errors.length > 0) notify(I18n.tr("%1 could not be deleted: %2").arg(r.errors.length).arg(FilesText.error(r.errors[0])), "bad");
                else notify(I18n.tr("Deleted %1 item(s).").arg(r.removed), "good");
                if (results !== null) results = results.filter(e => paths.indexOf(e.path) < 0);
                refresh();
            });
        } else if (d.kind === "leave") {
            doTransfer(d.items, d.dest, d.move);
        } else if (d.kind === "replace") {
            dialog = ({ kind: "" });
            picked([d.path]);
        }
    }
    function closeDialog() { dialog = ({ kind: "" }); }

    // ---------------------------------------------------------------- choosing for an app
    function rules() {                          // what an app wants to see: only folders, or files of some kinds
        if (pick === null) return {};
        if (pick.mode === "folder" || pick.mode === "files") return { rules: [] };
        const f = pick.filters[pickFilter];
        return f ? { rules: f.rules } : {};
    }
    onPickFilterChanged: if (loaded) refresh()

    // what the button would give to the app: files, or the folder that is shown
    readonly property var pickable: pick === null ? [] : selectedRows.filter(r => !r.bad && r.kind === (pick.mode === "folder" || pick.mode === "files" ? "dir" : "file")).map(r => r.path)
    readonly property bool pickReady: {
        if (pick === null || path === "") return false;
        if (pick.mode === "save") return pickName.trim() !== "";
        if (pick.mode === "open") return pickable.length > 0 || (selectedRows.length === 1 && selectedRows[0].kind === "dir");
        return results === null || pickable.length > 0;
    }
    onSelectedRowsChanged: if (pick !== null && pick.mode === "save" && selectedRows.length === 1 && selectedRows[0].kind === "file") pickName = selectedRows[0].name

    function pickSubmit() {
        if (!pickReady) return;
        const here = pickable.length > 0 ? pickable : [path];
        if (pick.mode === "save") {
            const name = pickName.trim();
            if (name.indexOf("/") >= 0 || name === "." || name === "..") { notify(FilesText.error({ code: "invalid" }), "bad"); return; }
            const to = join(path, name);
            request("stat", { area: "open", path: to }, (ok, d) => {
                if (ok && d.entry.kind === "dir") { pickName = ""; go("open", to); }                // (the name of a folder: into it)
                else if (ok) dialog = ({ kind: "replace", title: I18n.tr("Replace “%1”?").arg(name), text: I18n.tr("There is a file with this name already. What is in it will be lost."), ok: I18n.tr("Replace"), danger: true, path: to });
                else picked([to]);
            });
        } else if (pick.mode === "open") {
            if (pickable.length === 0) open(selectedRows[0]);
            else picked(pick.many ? here : [here[0]]);
        } else if (pick.mode === "files") {
            request("fresh", { area: "open", path: here[0], names: pick.names }, (ok, d) => { if (ok) picked(d.paths); else notify(FilesText.error(d), "bad"); });
        } else {
            picked(pick.many ? here : [here[0]]);
        }
    }
}
