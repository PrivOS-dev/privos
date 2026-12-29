"""Settings > Privacy and security > Key of the disk for shellpreview.py: pictures, and a scripted run, with the real root side (branding/keystick) and files as disks.

    python3 -I keystickpreview.py root SOCKET FOLDER SCENE      the socket of the root side. It watches FOLDER: a file plug-sdb or unplug-sda does just that

Scenes: settings-privacy-keystick (a stick and the emergency code), -make (another stick is made), -code (a new code), -old (only a passphrase opens the disk),
-plain (the disk is not encrypted), -chip (the chip of the computer and a passphrase), -chip-changed (it does not open the disk any more), -setup (it is set up)"""
import base64
import hashlib
import json
import os
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
CODE, PHRASE = '7k3f-9tbn-c2vx-h8rd-j5sg-4pke', 'from long ago'


class PaperChip:
    """stands in for privos-tpm (chiptest.py has the real one)"""
    state = works = 'ok'

    def __call__(self, what, blob='', input=b''):
        if what in ('state', 'check'):
            return self.state if what == 'state' else self.works, b''
        if what == 'make':
            key, self.works = os.urandom(64), 'ok'
            return 'ok', base64.b64encode(key + hashlib.sha256(input).digest()) + b' ' + key.hex().encode()
        raw = base64.b64decode(blob)
        return (self.works, b'') if self.works != 'ok' else ('ok', raw[:64]) if raw[64:] == hashlib.sha256(input).digest() else ('wrong', b'')


def computer(sc):
    """-> (the made-up computer, the root side)"""
    import keysticktest
    import stick
    w = keysticktest.World()
    w.kernel(stick)
    mbr = 'label: dos\nstart=1MiB, type=c\n'
    disk, a = w.disk('nvme0n1p3', 24), w.disk('sda', 96, table=mbr)
    w.disk('sdb', 80, table=mbr)
    w.unplug('nvme0n1p3')
    key, old = os.urandom(64), any(x in sc for x in ('old', 'chip', 'setup'))
    w.chip = stick._chip = PaperChip()
    stick.format_disk(disk, 'phrase' if old else 'stick', PHRASE.encode() if old else key)
    number = stick.header(disk)['uuid']
    if not old:
        stick.add(disk, key, 'code', CODE.encode())
        stick.write_key(a, 'stick', number, key)
    K = w.helper(stick, disk if 'plain' not in sc else '', number)
    if not old:
        K.store(K.NAMES, {'0': {'kind': 'stick', 'name': 'DataTraveler 3.0', 'id': stick.key_id(key), 'made': 1798459200}, '1': {'kind': 'code', 'made': 1798459200}})
    if old:
        w.unplug('sda')
    if sc.startswith('settings-privacy-keystick-chip') or 'setup' in sc:
        stick.add(disk, PHRASE.encode(), 'code', CODE.encode())
        K.store(K.NAMES, {'1': {'kind': 'code', 'made': 1798459200}, '2': {'kind': 'chip', 'made': 1798459200}})
    if sc.startswith('settings-privacy-keystick-chip'):
        blob, key = stick.chip_make(PHRASE)
        stick.add(disk, CODE.encode(), 'chip', stick.secret('chip', key, PHRASE), blob=blob)
        stick.remove(disk, 0)
        w.chip.works = 'changed' if 'changed' in sc else 'ok'
    if 'flow' in sc:
        w.unplug('sdb')
    return w, K


def root_side(path, folder, sc):
    w, K = computer(sc)
    door = socket.socket(socket.AF_UNIX)
    door.bind(path)
    door.listen(4)

    def hands():                                           # that plug and unplug
        while True:
            for n in os.listdir(folder):
                if n.startswith(('plug-', 'unplug-')):
                    getattr(w, n.split('-')[0])(n.split('-')[1])
                    os.unlink(os.path.join(folder, n))
                if n.startswith('chip-'):
                    w.chip.works = n.split('-')[1]
                    os.unlink(os.path.join(folder, n))
            time.sleep(0.1)
    threading.Thread(target=hands, daemon=True).start()

    def serve(conn):
        K.session(conn.makefile('rb', buffering=0), conn.makefile('wb', buffering=0))
        conn.close()
    while True:
        threading.Thread(target=serve, args=(door.accept()[0],), daemon=True).start()


def patches(sc, sock, _status):
    out = {'Keystick.qml': [('path: "/run/privos/keystick.sock"', 'path: "%s"' % sock)]}
    form = {'settings-privacy-keystick-make': 'make', 'settings-privacy-keystick-code': 'code', 'settings-privacy-keystick-setup': 'chip'}.get(sc)
    if form:
        out['SetKeystick.qml'] = [('    readonly property bool encrypted:', '    Timer { interval: 300; running: Keystick.ways.length > 0 && card.form === ""; onTriggered: { card.begin("%s", 1); %s } }\n    readonly property bool encrypted:'
                                   % (form, 'Keystick.ask({ do: "code", password: "right" });' if form == 'code' else ''))]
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
    readonly property string dir: Quickshell.env("PREVIEW_ROOT")
    function hand(what) { Quickshell.execDetached(["touch", dir + "/" + what]); }
    function write(text) { for (const c of text) ev.keyClickChar(c, Qt.NoModifier, -1); }
    function seen(it, f) {
        if (!it || !it.visible || it.opacity === 0) return null;
        for (let i = it.children.length - 1; i >= 0; --i) { const r = seen(it.children[i], f); if (r) return r; }
        return f(it) ? it : null;
    }
    function named(what) { return seen(root, i => i.label === what || (i.text === what && i.label === undefined)); }
    function begins(what) { return seen(root, i => typeof i.text === "string" && i.label === undefined && i.text.indexOf(what) === 0); }
    // the button of the row with this title
    function inRow(title, label) { const r = seen(root, i => i.title !== undefined && i.hint !== undefined && i.control !== undefined && String(i.title).indexOf(title) === 0); return r ? seen(r, i => i.label === label) : null; }
    function flick() { return seen(root, i => i.contentHeight !== undefined && i.flickableDirection !== undefined && i.height > 300); }
    function click(i) {
        if (!i) { console.log("FLOW-NOTE nothing to click"); return; }
        const f = flick(), y = i.mapToItem(f.contentItem, 0, i.height / 2).y;
        f.contentY = Math.max(0, Math.min(f.contentHeight - f.height, y - f.height / 2));
        ev.mouseClick(i, i.width / 2, i.height / 2, Qt.LeftButton, Qt.NoModifier, -1);
    }
    function field(hint) { return seen(root, i => i.placeholder === hint && i.input !== undefined); }
    function fill(hint, text) { const f = field(hint); click(f); f.input.forceActiveFocus(); f.input.text = ""; write(text); }
    function pass(what) { fill("Root's password", what); ev.keyClick(Qt.Key_Return, Qt.NoModifier, -1); }
    function is(a, b) { return JSON.stringify(a) === JSON.stringify(b) || JSON.stringify(a) + " is not " + JSON.stringify(b); }
    function kinds() { return Keystick.ways.map(w => w.kind); }
    function groups() { const m = /group (\d) and group (\d)/.exec(begins("Is it written down right?").text), g = Keystick.code.split("-"); return g[m[1] - 1] + " " + g[m[2] - 1]; }
    property string kept: ""
    function twice(what) { fill("New passphrase of the disk, at least 8 characters", what); fill("The same once more", what); }
    // the window is closed, something happens to the chip, and it is opened again
    function meanwhile(what) { Session.settingsOpen = false; hand(what); again.restart(); }
    Timer { id: again; interval: 700; onTriggered: Session.settingsOpen = true }
    FlowRunner {
        id: runner
        say: () => JSON.stringify({ now: Keystick.now, message: Keystick.message, busy: Keystick.busy })
        steps: Quickshell.env("PREVIEW_SCENE") === "keystick-flow-old" ? old : Quickshell.env("PREVIEW_SCENE") === "keystick-flow-chip" ? chip : normal
        readonly property var normal: [
            { name: "the card says what opens the disk", until: () => begins("Key stick: DataTraveler 3.0") && begins("Made on 28 December 2026. It is plugged in.") && begins("Emergency code") && named("Another key stick") && named("When the key stick is pulled out") },
            { name: "another key stick: there is no other one yet", run: () => click(inRow("Another key stick", "Make ...")), until: () => begins("Plug in the stick now."), check: () => is([!!named("Choose ..."), !!named("Make"), !!named("Erase and make")], [true, false, false]) },
            { name: "... it is plugged in and shows up by itself", run: () => hand("plug-sdb"), until: () => begins("Ultra Fit") && begins("It opens the disk") && begins("Not needed: the files on it stay."), check: () => is([!!field("Root's password"), !!field("Emergency code or passphrase of the disk")], [true, false]) },
            { name: "... a wrong password", run: () => pass("wrong"), until: () => begins("That is not root's password."), check: () => is(kinds(), ["stick", "code"]) },
            { name: "... the right one: it is made", run: () => pass("right"), until: () => begins("Key stick: Ultra Fit"), check: () => is([kinds(), !!begins("It opens the disk"), Keystick.now.unlocked], [["stick", "code", "stick"], false, true]) },
            { name: "when it is pulled out: lock the screen, without asking for the password again", run: () => click(named("Nothing")), until: () => named("Lock the screen") },
            { name: "... chosen", run: () => click(named("Lock the screen")), until: () => Keystick.now.pulled === "lock" && !Keystick.busy },
            { name: "a new emergency code", run: () => click(inRow("Emergency code", "New code ...")), until: () => named("Show the new code") },
            { name: "... it is shown, in six groups", run: () => click(named("Show the new code")), until: () => Keystick.code.length === 29 && begins("Is it written down right?"), check: () => is(Keystick.code.split("-").every(g => named(g) !== null), true) },
            { name: "... wrong groups", run: () => { root.kept = Keystick.code; const f = seen(root, i => i.input !== undefined && i.placeholder === "" && !i.secret); click(f); f.input.forceActiveFocus(); write("2222 3333"); }, until: () => begins("That is not right.") },
            { name: "... it does not count yet", run: () => click(named("Done")), check: () => is(Keystick.busy, false) },
            { name: "... the right ones", run: () => { const f = seen(root, i => i.input !== undefined && i.placeholder === "" && !i.secret); f.input.text = ""; f.input.forceActiveFocus(); write(groups()); }, until: () => !begins("That is not right.") },
            { name: "... it counts, and nobody sees it any more", run: () => click(named("Done")), until: () => !Keystick.busy && Keystick.code === "" && !begins("Is it written"), check: () => is([kinds().filter(k => k === "code").length, JSON.stringify(Keystick.now).indexOf(root.kept)], [1, -1]) },
            { name: "the first stick is lost", run: () => hand("unplug-sda"), until: () => !Keystick.ways[0].here },
            { name: "... it is removed", run: () => click(inRow("Key stick: DataTraveler 3.0", "Remove ...")), until: () => begins("After that this does not open the disk any more: Key stick: DataTraveler 3.0"), check: () => is(!!field("Emergency code or passphrase of the disk"), false) },
            { name: "... gone", run: () => click(named("Remove")), until: () => !Keystick.busy && !begins("Key stick: DataTraveler 3.0"), check: () => is(kinds().sort(), ["code", "stick"]) },
            { name: "no stick at all: a change takes the code", run: () => hand("unplug-sdb"), until: () => Keystick.sticks.length === 0 },
            { name: "... it is asked for", run: () => click(inRow("Key stick: Ultra Fit", "Remove ...")), until: () => field("Emergency code or passphrase of the disk") },
            { name: "... something wrong", run: () => { fill("Emergency code or passphrase of the disk", "not the code"); click(named("Remove")); }, until: () => begins("That does not open the disk."), check: () => is(kinds().length, 2) },
            { name: "... the last stick stays without that", run: () => click(named("Cancel")), until: () => !named("Cancel") },
            { name: "the window closes: the connection is gone, and with it the password", run: () => { Session.settingsOpen = false; }, until: () => !Keystick.wanted && Keystick.ways.length === 0 },
            { name: "... opened again: it is asked for again", run: () => { Session.settingsOpen = true; }, until: () => begins("Key stick: Ultra Fit"), check: () => is([Keystick.now.unlocked, Keystick.now.pulled], [false, "lock"]) }
        ]
        readonly property var chip: [
            { name: "a computer with a chip, a disk with a passphrase: first a code", until: () => named("The chip of this computer") && begins("With it your passphrase opens the disk in this computer only"), check: () => is([begins("With it your passphrase").text.indexOf("Make an emergency code first") > 0, !!inRow("The chip of this computer", "Set up ...")], [true, false]) },
            { name: "... made", run: () => click(inRow("Emergency code", "Make ...")), until: () => named("Show the new code") },
            { name: "... shown", run: () => pass("right"), until: () => begins("Is it written down right?") },
            { name: "... it takes something that opens the disk", run: () => { root.kept = Keystick.code; const f = seen(root, i => i.input !== undefined && i.placeholder === "" && !i.secret); click(f); f.input.forceActiveFocus(); write(groups()); }, until: () => field("Emergency code or passphrase of the disk") },
            { name: "... typed", run: () => { fill("Emergency code or passphrase of the disk", "from long ago"); click(named("Done")); }, until: () => !Keystick.busy && kinds().indexOf("code") >= 0 && inRow("The chip of this computer", "Set up ...") },
            { name: "the chip is set up: it says what changes", run: () => click(inRow("The chip of this computer", "Set up ...")), until: () => begins("The start asks for the passphrase as ever") && begins("Keep the emergency code"), check: () => is(begins("The start asks").text.indexOf("After that the passphrase you have now opens nothing on its own.") > 0, true) },
            { name: "... with a new passphrase, twice, and the old one", run: () => { twice("a better one"); fill("Emergency code or passphrase of the disk", "from long ago"); }, until: () => named("Set up") },
            { name: "... done: chip and code, no passphrase alone", run: () => click(named("Set up")), until: () => !Keystick.busy && begins("Chip of this computer and passphrase"), check: () => is([kinds().sort(), !!begins("The start asks"), !!named("The chip of this computer")], [["chip", "code"], false, false]) },
            { name: "Secure Boot was changed: the row says that the chip does not open the disk any more", run: () => meanwhile("chip-changed"), until: () => seen(root, i => typeof i.text === "string" && i.text.indexOf("It does not open the disk any more: this computer starts differently") >= 0) },
            { name: "... renewed: its passphrase is not enough", run: () => click(inRow("Chip of this computer", "Renew ...")), until: () => begins("The start asks for the passphrase as ever"), check: () => is(begins("The start asks").text.indexOf("After that") , -1) },
            { name: "... it says so", run: () => { twice("a third one"); fill("Emergency code or passphrase of the disk", "a better one"); pass("right"); }, until: () => begins("That does not open the disk.") },
            { name: "... the emergency code is", run: () => { fill("Emergency code or passphrase of the disk", root.kept); click(named("Renew")); }, until: () => !Keystick.busy && Keystick.ways.every(w => w.works === "ok") && !begins("The start asks"), check: () => is(kinds().sort(), ["chip", "code"]) },
            { name: "without the chip again", run: () => click(inRow("Chip of this computer", "Remove ...")), until: () => begins("Instead of the chip a passphrase alone opens the disk then") && named("Remove the chip") },
            { name: "... a passphrase alone", run: () => { twice("the old way"); fill("Emergency code or passphrase of the disk", "a third one"); click(named("Remove the chip")); }, until: () => !Keystick.busy && kinds().indexOf("chip") < 0, check: () => is([kinds().sort(), !!inRow("The chip of this computer", "Set up ...")], [["code", "phrase"], true]) }
        ]
        readonly property var old: [
            { name: "only a passphrase opens the disk", until: () => named("Passphrase") && named("A USB stick as the key") && begins("There is none yet."), check: () => is([!!named("Remove ..."), !!named("When the key stick is pulled out")], [false, false]) },
            { name: "a stick as the key", run: () => { hand("plug-sdb"); click(inRow("A USB stick as the key", "Make ...")); }, until: () => begins("Ultra Fit") && field("Emergency code or passphrase of the disk") },
            { name: "... together with a passphrase, which has to be typed twice", run: () => click(named("with a passphrase")), until: () => begins("Every start needs both.") && field("The same once more") },
            { name: "... two different ones", run: () => { fill("New passphrase of the disk, at least 8 characters", "together now"); fill("The same once more", "together nov"); }, until: () => begins("The two are not the same.") },
            { name: "... alone after all", run: () => click(named("alone")), until: () => !field("The same once more") },
            { name: "... made with the old passphrase", run: () => { fill("Emergency code or passphrase of the disk", "from long ago"); pass("right"); }, until: () => begins("Key stick: Ultra Fit"), check: () => is(kinds(), ["phrase", "stick"]) },
            { name: "... it says that the passphrase still opens it", until: () => begins("It opens the disk without the stick.") },
            { name: "the passphrase has to stay as long as there is no code", run: () => click(inRow("Passphrase", "Remove ...")), until: () => named("Remove") },
            { name: "... it says why", run: () => click(named("Remove")), until: () => begins("Make an emergency code first."), check: () => is(kinds(), ["phrase", "stick"]) },
            { name: "a code", run: () => click(inRow("Emergency code", "Make ...")), until: () => named("Show the new code") },
            { name: "... shown", run: () => click(named("Show the new code")), until: () => begins("Is it written down right?") },
            { name: "... typed", run: () => { const f = seen(root, i => i.input !== undefined && i.placeholder === "" && !i.secret); click(f); f.input.forceActiveFocus(); write(groups()); click(named("Done")); }, until: () => !Keystick.busy && kinds().indexOf("code") >= 0 },
            { name: "now the passphrase can go: only the stick and the code", run: () => click(inRow("Passphrase", "Remove ...")), until: () => named("Remove") },
            { name: "... gone", run: () => click(named("Remove")), until: () => !Keystick.busy && kinds().indexOf("phrase") < 0, check: () => is(kinds().sort(), ["code", "stick"]) }
        ]
    }
}
'''


if __name__ == '__main__':
    if sys.argv[1] == 'root':
        root_side(*sys.argv[2:5])
