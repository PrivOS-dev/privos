pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io

// Who sees the screen right now. An app that may see a screen or a window has a connection to this shell for as long as it does (Portal.qml): the red sign in
// the bar. It gets pictures only after "go on", so never without the sign, none while the screen is locked ("pause"), and "stop" ends it.
Singleton {
    id: root
    property var list: []                    // { line, app, what ("screen" or "window"), name }
    readonly property bool active: list.length > 0
    readonly property string who: list.map(c => nameOf(c.app)).filter((n, i, a) => a.indexOf(n) === i).join(", ")

    function entryOf(id) { return DesktopEntries.applications.values.find(a => a.id === id) ?? null; }
    function nameOf(id) { return entryOf(id)?.name ?? (id !== "" ? id : I18n.tr("A program")); }

    function add(line, q) { list = list.concat([{ line: line, app: q.app, what: q.what, name: q.name }]); hide(); }      // (it goes on when that is done)
    function drop(line) { if (list.some(c => c.line === line)) list = list.filter(c => c.line !== line); }
    function say(c, word) { c.line.write(word + "\n"); c.line.flush(); }
    function sayAll() { for (const c of list) say(c, Session.locked ? "pause" : "go on"); }
    function stop(c) { say(c, "stop"); }
    function stopAll() { for (const c of list) say(c, "stop"); }
    Connections { target: Session; function onLockedChanged() { root.sayAll(); } }

    // what the others do not see when a whole screen is shared: notifications, the cards with passwords and QR codes, and Files as long as the vault is open.
    // Hyprland paints them black in every picture of the screen, so only as long as somebody looks: a screenshot of your own shall show them.
    readonly property bool vault: active && (Vault.open || closed.running)
    property bool again: false
    function rules() {
        return 'hl.layer_rule({ name = "privos-not-shared", match = { namespace = "^privos-(notifications|type|qr)$" }, no_screen_share = true, enabled = ' + root.active + ' }) '
             + 'hl.window_rule({ name = "privos-vault-not-shared", match = { title = "^PrivOS Files$" }, no_screen_share = true, enabled = ' + root.vault + ' })';
    }
    function hold() { for (const c of list) say(c, "pause"); hide(); }          // no picture before the new rules are there
    function hide() {
        if (talk.running) { root.again = true; return; }
        talk.command = [HyprConf.hyprctl, "eval", rules()];
        talk.running = true;
    }
    Process {
        id: talk
        stdout: StdioCollector {
            onStreamFinished: {
                if (text.trim() !== "ok") {                     // (what the question has promised would not be true: nobody sees anything then)
                    console.warn("sharing the screen: the rules are refused:", text.trim());
                    root.again = false;
                    root.stopAll();
                } else if (!root.again) root.sayAll();
            }
        }
        onRunningChanged: if (!running && root.again) { root.again = false; root.hide(); }
    }
    onActiveChanged: if (!active) { Session.castOpen = false; hide(); }
    onVaultChanged: hold()
    Timer { id: closed; interval: 1000 }
    Connections { target: Vault; function onOpenChanged() { if (!Vault.open) closed.restart(); } }                                       // (its last picture is still there for a moment)
    Connections { target: Hyprland; function onRawEvent(event) { if (event.name === "configreloaded" && root.active) root.hold(); } }      // (it has forgotten the rules then)
}
