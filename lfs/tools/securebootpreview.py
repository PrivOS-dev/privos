"""Settings > Privacy and security > Secure Boot for shellpreview.py: pictures, and a scripted run, with the real root side (branding/secureboot) and a made-up UEFI
(secureboottest.py). Nothing of the UEFI of this computer is read or written.

    python3 -I securebootpreview.py root SOCKET FOLDER SCENE      the socket of the root side. It watches FOLDER: a file "hand-restart" does just that

Scenes: settings-privacy-secureboot (the UEFI takes keys), -form (it is turned on), -keys (the UEFI has other keys), -on, -unsigned (a file of the start was changed),
-old (a newer boot loader), -none (a computer without UEFI)"""
import json
import os
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def computer(sc):
    """-> (the made-up computer, the root side)"""
    import importlib.machinery
    import importlib.util
    import secureboottest as T
    with open(os.environ.get('KERNEL') or os.path.join(HERE, '..', 'rootfs', 'boot', 'vmlinuz-privos'), 'rb') as f:
        kernel = f.read()
    keys = os.path.join(os.environ['PREVIEW_ROOT'], 'factory')
    os.makedirs(keys, exist_ok=True)
    w = T.World(kernel, setup=not any(x in sc for x in ('keys', 'flow')), factory=[T.certificate(keys, 'Factory')])
    loader = importlib.machinery.SourceFileLoader('privos_secureboot', os.path.join(T.SIDE, 'privos-secureboot'))
    P = importlib.util.module_from_spec(importlib.util.spec_from_loader('privos_secureboot', loader))
    loader.exec_module(P)
    P.sb, P.restart = w.sb, lambda: None
    w.sb.encrypted = lambda: True
    if any(x in sc for x in ('-on', '-unsigned', '-old')):
        w.sb.turn_on(True)
        w.uefi.restart()
    if 'unsigned' in sc:
        w.put('grub/grub.cfg', b'another menu\n')
    if 'old' in sc:
        w.grub = 'two'
    if 'none' in sc:
        os.rename(w.sb.VARS, w.sb.VARS + '.away')
    return w, P


def root_side(path, folder, sc):
    w, P = computer(sc)
    door = socket.socket(socket.AF_UNIX)
    door.bind(path)
    door.listen(4)

    def setup():
        os.unlink(w.uefi.path('PK', w.sb.GLOBAL))
        w.uefi.mode()
        w.uefi.restart()

    def newer():
        w.grub = 'two'
    hands = {'hand-restart': w.uefi.restart, 'hand-setup': setup, 'hand-newer': newer, 'hand-change': lambda: w.put('grub/grub.cfg', b'another menu\n'), 'hand-back': lambda: w.put('grub/grub.cfg', b'the menu\n')}

    def watch():
        while True:
            for n in os.listdir(folder):
                if n in hands:
                    hands[n]()
                    os.unlink(os.path.join(folder, n))
            time.sleep(0.1)
    threading.Thread(target=watch, daemon=True).start()

    def serve(conn):
        me = {'open': False}
        f = conn.makefile('rwb', buffering=0)
        for line in f:
            try:
                ans = P.answer(json.loads(line), me)
            except (w.sb.Trouble, OSError) as e:
                print('securebootpreview: %s' % e, file=sys.stderr)
                ans = {'ok': False, 'error': e.what if isinstance(e, w.sb.Trouble) else 'failed'}
            f.write((json.dumps(ans | {'unlocked': me['open']}) + '\n').encode())
        conn.close()
    while True:
        threading.Thread(target=serve, args=(door.accept()[0],), daemon=True).start()


def patches(sc, sock, _status):
    out = {'SecureBoot.qml': [('path: "/run/privos/secureboot.sock"', 'path: "%s"' % sock)]}
    if sc.endswith('-form'):
        out['SetSecureBoot.qml'] = [('    readonly property var now: SecureBoot.now', '    Timer { interval: 300; running: card.how === "ready" && card.form === ""; onTriggered: card.begin("on") }\n    readonly property var now: SecureBoot.now')]
    return out


FLOW = r'''import QtQuick
import QtTest
import Quickshell
Item {
    id: root
    anchors.fill: parent
    Rectangle { anchors.fill: parent; color: Theme.bg }
    SettingsView { id: view; anchors.fill: parent }
    TestEvent { id: ev }
    function hand(what) { Quickshell.execDetached(["touch", Quickshell.env("PREVIEW_ROOT") + "/hand-" + what]); }
    function write(text) { for (const c of text) ev.keyClickChar(c, Qt.NoModifier, -1); }
    function seen(it, f) {
        if (!it || !it.visible || it.opacity === 0) return null;
        for (let i = it.children.length - 1; i >= 0; --i) { const r = seen(it.children[i], f); if (r) return r; }
        return f(it) ? it : null;
    }
    function named(what) { return seen(root, i => i.label === what || (i.text === what && i.label === undefined)); }
    function begins(what) { return seen(root, i => typeof i.text === "string" && i.label === undefined && i.text.indexOf(what) === 0); }
    function flick() { return seen(root, i => i.contentHeight !== undefined && i.flickableDirection !== undefined && i.height > 300); }
    function click(i) {
        if (!i) { console.log("FLOW-NOTE nothing to click"); return; }
        const f = flick(), y = i.mapToItem(f.contentItem, 0, i.height / 2).y;
        f.contentY = Math.max(0, Math.min(f.contentHeight - f.height, y - f.height / 2));
        ev.mouseClick(i, i.width / 2, i.height / 2, Qt.LeftButton, Qt.NoModifier, -1);
    }
    function pass(what) {
        const f = seen(root, i => i.placeholder === "Root's password" && i.input !== undefined);
        click(f); f.input.forceActiveFocus(); f.input.text = ""; write(what); ev.keyClick(Qt.Key_Return, Qt.NoModifier, -1);
    }
    function is(a, b) { return JSON.stringify(a) === JSON.stringify(b) || JSON.stringify(a) + " is not " + JSON.stringify(b); }
    // the window is closed, something happens to the computer, and it is opened again
    function meanwhile(what) { Session.settingsOpen = false; hand(what); again.restart(); }
    Timer { id: again; interval: 700; onTriggered: Session.settingsOpen = true }
    FlowRunner {
        id: runner
        say: () => JSON.stringify({ how: SecureBoot.how, now: SecureBoot.now, message: SecureBoot.message, busy: SecureBoot.busy })
        steps: [
            { name: "the UEFI has the keys of somebody else: what to do", until: () => named("It is on, but not with your keys") && begins("First the UEFI has to forget the keys it has."), check: () => is([SecureBoot.how, !!named("Turn on ..."), !!named("To the UEFI menu")], ["keys", false, true]) },
            { name: "... to its menu: it says that the computer restarts", run: () => click(named("To the UEFI menu")), until: () => begins("The computer restarts now") && named("Restart") },
            { name: "... not now", run: () => click(named("Cancel")), until: () => !begins("The computer restarts now") },
            { name: "the UEFI has forgotten them", run: () => meanwhile("setup"), until: () => SecureBoot.how === "ready" && named("It is off") && named("Turn on ...") },
            { name: "it is turned on: what that means for other systems is said first", run: () => click(named("Turn on ...")), until: () => begins("Other systems on this computer") && begins("A stick with PrivOS") && named("Keep the certificates of the manufacturer") },
            { name: "... a wrong password", run: () => pass("wrong"), until: () => begins("That is not root's password."), check: () => is(SecureBoot.how, "ready") },
            { name: "... the right one: it counts from the next start on", run: () => pass("right"), until: () => named("It counts from the next start on") && !SecureBoot.busy, check: () => is([SecureBoot.how, !!named("Restart"), !!begins("Other systems"), SecureBoot.now.unsigned], ["restart", true, false, []]) },
            { name: "after the start: it is on", run: () => meanwhile("restart"), until: () => named("It is on"), check: () => is([SecureBoot.how, !!named("A newer boot loader"), !!begins("Without a valid signature")], ["on", false, false]) },
            { name: "somebody has changed the menu of the start: it is said in red", run: () => meanwhile("change"), until: () => begins("Without a valid signature: grub/grub.cfg.") },
            { name: "... it is as before again", run: () => meanwhile("back"), until: () => named("It is on") && !begins("Without a valid signature") },
            { name: "a newer boot loader came with an update", run: () => meanwhile("newer"), until: () => named("A newer boot loader") && named("Renew ...") },
            { name: "... renewed", run: () => click(named("Renew ...")), until: () => begins("The boot loader is built again") },
            { name: "... with the password", run: () => pass("right"), until: () => !SecureBoot.busy && !named("A newer boot loader"), check: () => is(SecureBoot.how, "on") },
            { name: "turned off again, without the password this time", run: () => click(named("Turn off ...")), until: () => begins("The plain boot loader comes back") && named("Turn off") },
            { name: "... off", run: () => click(named("Turn off")), until: () => !SecureBoot.busy && SecureBoot.how === "ready" && named("It is off") }
        ]
    }
}
'''


if __name__ == '__main__':
    if sys.argv[1] == 'root':
        root_side(*sys.argv[2:5])
