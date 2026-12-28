pragma Singleton
import QtQuick
import Quickshell
import "vault.js" as V

// The vault as the whole shell sees it: the store of the Files window (it talks to the helper, the only process that has the key), and what the vault keeps
// besides files: logins, 2FA codes and notes. The pages in the Files window, the card that types a login and the one that reads QR codes (VaultCards.qml)
// take everything from here. A password comes over only to be shown or changed: copying and typing is done by the helper itself.
Singleton {
    id: root

    readonly property FilesStore store: files
    readonly property bool open: files.vaultOpen
    readonly property bool quiet: open && !files.shown           // open, and no window shows it: the bar does
    property bool away: false                                    // the Files window makes room for a moment: the screen is being read

    FilesStore {
        id: files
        onJobChanged: Session.filesBusy = job !== null
        onPageRefresh: root.read(page)
        onQueryChanged: if (page === "notes" && !lockPage) root.read("notes")
        onVaultOpenChanged: if (!vaultOpen) root.forget()
    }
    // the app lock of Files is one for the vault, too
    Connections { target: AppLock; function onOpenChanged() { if (root.open && AppLock.isLocked("privos-files")) files.lockVault(""); } }

    // shows a page of it in the Files window: "files", "logins", "codes" or "notes"
    function show(page) {
        if (!Session.filesOpen) { Session.vaultPage = page; Session.filesOpen = true; return; }
        files.goPage(page);
        Start.front("title:^PrivOS Files$");
    }

    // ---------------------------------------------------------------- the lists
    property var logins: []                  // { id, title, user, url, changed, has (a password), note, code (a 2FA code belongs to it), same (password as another one), short }
    property var codes: []                   // { id, issuer, name, code, period, until (ms) }
    property var notes: []                   // { path, name, folder, time, head }
    property var have: ({})                  // which of them were read: { logins: true }
    property string bad: ""                  // why one cannot be read
    property bool reading: false

    function read(what, byItself) {
        if (!root.open) return;
        if (what === "codes") root.reading = true;
        files.request(what, what === "notes" ? { query: files.query } : {}, (ok, d) => {
            if (what === "codes") root.reading = false;
            if (!root.open) return;
            root.bad = ok ? "" : FilesText.error(d);
            if (!ok) return;
            const now = Date.now();
            if (what === "logins") root.logins = V.sorted(d.logins);
            else if (what === "notes") root.notes = d.notes;
            else root.codes = d.codes.map(c => Object.assign(c, { until: now + c.left * 1000 })).sort((a, b) => (a.issuer || a.name).localeCompare(b.issuer || b.name));
            root.have = Object.assign({}, root.have, { [what]: true });
        }, byItself);
        if (what === "logins") read("codes", byItself);          // (a login shows its code)
    }
    function forget() {
        root.logins = []; root.codes = []; root.notes = []; root.have = ({}); root.bad = ""; root.reading = false;
        root.used = ({}); root.recent = []; root.typed = ({ id: "", win: "", at: 0 });
    }

    // codes change with the clock: somebody who shows them adds 1 to `watching` as long as they are seen
    property int watching: 0
    property real now: Date.now()
    Timer {
        interval: 500
        repeat: true
        triggeredOnStart: true
        running: root.watching > 0 && root.open
        onTriggered: { root.now = Date.now(); if (!root.reading && root.codes.some(c => c.until <= root.now)) root.read("codes", true); }
    }
    function codeOf(id) { return root.codes.find(c => c.id === id) ?? null; }

    // ---------------------------------------------------------------- what every page and card does
    // what: { login, what: "user", "password" or "code" }, { code } or { text }; said(ok, sentence): else the Files window says it
    function copy(what, said) {
        files.request("copy", what, (ok, d) => {
            const text = !ok ? FilesText.error(d) : d.secret ? I18n.tr("Copied. In 30 seconds it is gone from the clipboard.") : I18n.tr("Copied.");
            if (said) said(ok, text); else files.notify(text, ok ? "good" : "bad");
        });
    }
    function browse(url) { if (V.web(url) !== "") Quickshell.execDetached(["xdg-open", V.web(url)]); }
    signal scan()                                // reads the QR codes on the screen (VaultCards.qml)
    signal choose(string question, var done)     // asks for a file with the window that apps get (Portal.qml): done(path)

    // ---------------------------------------------------------------- what was typed where (only until the vault is locked)
    property var used: ({})
    property var recent: []
    property var typed: ({ id: "", win: "", at: 0 })       // a password, and the window it went to
    function remember(win, id, what) {
        root.used = Object.assign({}, root.used, { [V.key(win)]: id });
        root.recent = [id].concat(root.recent.filter(i => i !== id));
        root.typed = { id: what === "both" || what === "password" ? id : "", win: win?.address ?? "", at: Date.now() };
    }
}
