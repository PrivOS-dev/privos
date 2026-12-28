import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland

// Two cards that use the vault without the Files window:
//   Super+P (`privos-shell type`)   types a login into the window in front (TypeCard.qml)
//   Super+C (`privos-shell qr`)     reads the QR codes that are on the screen (QrCard.qml)
// After the first the vault stays open until it was not used for a while; as long as no window shows that, the bar does.
Scope {
    id: root

    IpcHandler {
        target: "vault"
        function open(page: string): void { Vault.show(["logins", "codes", "notes"].indexOf(page) >= 0 ? page : "files"); }
        function type(): void { root.askType(); }
        function qr(): void { root.look(false); }
        function lock(): void { Vault.store.lockVault(""); }
        function state(): string { return JSON.stringify({ vault: Vault.store.vaultState, page: Vault.store.page, window: Session.filesOpen, type: Session.typeOpen, qr: Session.qrOpen, note: root.note, found: root.found.map(f => f.kind), logins: Vault.logins.length, codes: Vault.codes.length, notes: Vault.notes.length }); }
    }
    Connections { target: Vault; function onScan() { root.look(true); } }
    Connections { target: Session; function onLockedChanged() { if (Session.locked) { root.closeType(); root.closeQr(); } } }

    // which window is in front: asked from the window manager itself
    Process {
        id: front
        property var then: null
        function ask(f) { then = f; running = true; }
        command: [HyprConf.hyprctl, "-j", "activewindow"]
        stdout: StdioCollector {
            onStreamFinished: {
                let w = null;
                try { w = JSON.parse(text); } catch (e) {}
                const ok = w !== null && /^0x[0-9a-f]+$/.test(w.address ?? "") && w.class !== "org.quickshell";       // (not one of this shell)
                const f = front.then;
                front.then = null;
                if (f) f(ok ? { address: w.address, class: String(w.class ?? ""), title: String(w.title ?? "") } : null);
            }
        }
    }

    // ---------------------------------------------------------------- typing a login
    property var win: null                     // the window that gets it, or null: then it is copied
    property string note: ""                   // why nothing was typed the last time
    property var job: null                     // what is typed as soon as the window is in front again

    function askType() {
        if (Session.locked || root.job !== null) return;
        if (Session.typeOpen) { closeType(); return; }
        if (AppLock.isLocked("privos-files")) { AppLock.ask("privos-files", () => root.askType()); return; }
        closeQr();
        Session.launcherOpen = false;
        Session.powerOpen = false;
        root.note = "";
        front.ask(w => { root.win = w; Session.typeOpen = true; Vault.store.enter(null); });
    }
    function closeType() { if (Session.typeOpen) { Session.typeOpen = false; Vault.store.leave(); } }

    // the card goes first; then the window gets the keyboard back; and only when it really is the one in front the helper types
    function go(login, what, enter) {
        if (root.win === null) { Vault.copy({ login: login.id, what: what }, (ok, text) => { root.note = text; if (ok) { Vault.remember(null, login.id, what); copied.restart(); } }); return; }
        root.job = { login: login.id, what: what, enter: enter };
        root.note = "";
        Session.typeOpen = false;
        patience.restart();
    }
    Timer { id: copied; interval: 1600; onTriggered: root.closeType() }
    Connections {
        target: Hyprland
        enabled: root.job !== null
        function onRawEvent(event) { if (event.name === "closelayer" && event.data === "privos-type") { Start.front("address:" + root.win.address); settle.restart(); } }
    }
    Timer { id: settle; interval: 120; onTriggered: front.ask(w => root.send(w)) }
    Timer { id: patience; interval: 5000; onTriggered: root.failed(I18n.tr("The window did not come back to the front. Nothing was typed.")) }
    function send(w) {
        const j = root.job;
        if (j === null) return;
        if (w === null || w.address !== root.win.address) { root.failed(I18n.tr("Another window is in front now. Nothing was typed.")); return; }
        patience.stop();
        root.job = null;
        Vault.store.request("type", j, (ok, d) => {
            if (!ok) { root.failed(FilesText.error(d)); return; }
            Vault.remember(w, j.login, j.what);
            Vault.store.leave();
        });
    }
    function failed(why) {
        patience.stop();
        settle.stop();
        root.job = null;
        root.note = why;
        if (Session.locked) Vault.store.leave(); else Session.typeOpen = true;
    }

    LazyLoader {
        active: Session.typeOpen
        PanelWindow {
            screen: Screens.focusedScreen
            anchors { top: true; bottom: true; left: true; right: true }
            exclusionMode: ExclusionMode.Ignore
            color: "transparent"
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "privos-type"
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive
            Rectangle { anchors.fill: parent; color: "black"; opacity: 0.4 }
            MouseArea { anchors.fill: parent; onClicked: root.closeType() }
            // (not in the middle: the address of the website has to be seen)
            TypeCard { anchors.horizontalCenter: parent.horizontalCenter; y: Math.max(Theme.bar + 90, Math.min(parent.height - height - 20, parent.height * 0.24)); cards: root }
        }
    }

    // ---------------------------------------------------------------- reading QR codes
    property var found: []
    property string trouble: ""
    property bool looking: false

    // fromPage: the Files window asked for it. It gets out of the way until the card is closed.
    function look(fromPage) {
        if (Session.locked || root.looking) return;
        if (Session.qrOpen) { closeQr(); return; }
        if (AppLock.isLocked("privos-files")) { AppLock.ask("privos-files", () => root.look(fromPage)); return; }
        closeType();
        Session.launcherOpen = false;
        Session.powerOpen = false;
        Vault.away = fromPage;
        root.looking = true;
        Vault.store.enter(null);
        free.interval = fromPage ? 500 : 200;
        free.restart();
    }
    function again() { Session.qrOpen = false; root.looking = true; free.interval = 400; free.restart(); }
    Timer { id: free; onTriggered: root.scan() }           // (windows need a moment to fade out)
    function scan() {
        Vault.store.request("scan", { screens: Quickshell.screens.map(s => s.name) }, (ok, d) => {
            root.found = ok ? d.found : [];
            root.trouble = ok ? "" : FilesText.error(d);
            root.looking = false;
            if (Session.locked) { Vault.away = false; Vault.store.leave(); } else Session.qrOpen = true;
        });
    }
    function closeQr() {
        if (!Session.qrOpen) return;
        Session.qrOpen = false;
        root.found = [];
        Vault.away = false;
        Vault.store.leave();
    }

    LazyLoader {
        active: Session.qrOpen
        PanelWindow {
            screen: Screens.focusedScreen
            anchors { top: true; bottom: true; left: true; right: true }
            exclusionMode: ExclusionMode.Ignore
            color: "transparent"
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.namespace: "privos-qr"
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive
            Rectangle { anchors.fill: parent; color: "black"; opacity: 0.6 }
            MouseArea { anchors.fill: parent; onClicked: root.closeQr() }
            QrCard { anchors.centerIn: parent; cards: root }
        }
    }
}
