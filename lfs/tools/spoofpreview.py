"""Settings > Hardware Spoof for shellpreview.py: pictures, and a scripted run (spoof-flow), with the real root side (branding/spoof) in a made-up root folder.

    python3 -I spoofpreview.py root SOCKET FOLDER SCENE      the socket of the root side; one `spoof session` for every connection

Scenes: settings-spoof (off), -spoof-picked (the recommended values, not saved), -spoof-saved (a restart is needed), -spoof-on (in force, what is real is not
shown), -spoof-on-open (after root's password), -spoof-seen (with "what do programs see now"), -spoof-failed (the last start did not get through),
-spoof-vm (a virtual machine), -spoof-guest (nobody answers: the Private session)"""
import json
import os
import socket
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
CARD = ('NVIDIA GeForce RTX 4070 SUPER (NVK AD104)', 'zink Vulkan 1.4(NVIDIA GeForce RTX 4070 SUPER (NVK AD104))')
SERIALS = (('Samsung SSD 980 PRO 1TB', 'S5GXNX0T123456A'), ('WDC WD40EFAX-68JH4N1', 'WD-WX12D3456789'))


def in_force(r, want):
    """what the files of the made-up computer say while the values are in force"""
    import spooftest
    r.run('load')
    conf = r.json('/var/lib/privos/spoof.json')
    r.run('settled')
    r.put('/run/privos/spoof.json', json.dumps(r.json('/run/privos/spoof.json') | {'told': True}))
    r.put('/proc/privos_spoof', 'on=1\ncpuid=name\ntold=1\nram.kb=16300000\n')
    r.put('/proc/cpuinfo', '\n'.join(spooftest.CPUINFO % (i, 'AuthenticAMD', 25, 33, want['cpu'], 8, '') for i in range(16)))
    r.put('/proc/meminfo', 'MemTotal:       %d kB\n' % conf['ram']['kb'])
    for k, v in conf['board']['fields'].items():
        if os.path.exists(r.d + '/sys/class/dmi/id/' + k):
            r.put('/sys/class/dmi/id/' + k, v + '\n')
    r.put('/look', '#!/bin/sh\necho \'%s\'\n' % json.dumps({'cpu': want['cpu'], 'gl': conf['gpu']['gl'], 'vk': [conf['gpu']['vk']]}), 0o755)
    r.put('/sys/class/net/enp4s0/address', '6a:3f:91:c2:07:de\n')
    for i, (name, n) in enumerate(SERIALS):
        r.put('/sys/block/nvme%dn1/device/serial' % i, 'S8LQWC3V907714K\n' if i == 0 else 'QH-RT80V1127463\n')


def computer(sc):
    """-> the made-up computer of a scene"""
    import spooftest
    vm = 'vm' in sc.split('-')
    r = spooftest.Root(gl='' if vm else CARD[1], vk='' if vm else CARD[0], cards=(('0x10de', '0x2783'),), cpuid='no' if vm else 'name', flags='hypervisor' if vm else '')
    for i, (name, n) in enumerate(SERIALS):
        r.put('/sys/block/nvme%dn1/device/model' % i, name + '\n')
        r.put('/sys/block/nvme%dn1/device/serial' % i, n + '\n')
    r.put('/sys/class/net/enp4s0/address', '04:7c:16:11:22:33\n')
    r.put('/sys/class/net/enp4s0/device/vendor', '0x10ec\n')
    words = sc.split('-')
    if {'saved', 'on', 'seen', 'failed'} & set(words):
        p = r.ask({'do': 'state'})[0]['real']
        want = {k: p[k]['best'] for k in p}
        r.ask({'do': 'set', 'parts': want, 'password': 'right'})
        if 'failed' in words:
            r.put('/var/lib/privos/spoof-trying', '')
            r.run('load')
        elif 'saved' not in words:
            in_force(r, want)
    return r


def root_side(path, folder, sc):
    r = computer(sc)
    tool = os.path.join(folder, 'bin', 'privos-hardware')
    with open(tool, 'w') as f:
        f.write('#!/bin/sh\n' + ''.join("export %s='%s'\n" % kv for kv in r.env.items() if kv[0].startswith('PRIVOS_')) + 'exec python3 -I -B "%s" "$@"\n' % os.path.join(HERE, '..', 'branding', 'bin', 'privos-hardware'))
    os.chmod(tool, 0o755)
    door = socket.socket(socket.AF_UNIX)
    door.bind(path)
    door.listen(4)
    spoof = os.path.join(HERE, '..', 'branding', 'spoof', 'spoof')

    def serve(conn):
        subprocess.run([sys.executable, '-I', '-B', spoof, 'session'], env=r.env, stdin=conn, stdout=conn)
        conn.close()
    while True:
        threading.Thread(target=serve, args=(door.accept()[0],), daemon=True).start()


def patches(sc, sock, status):
    """what is changed in the copy of the shell"""
    out = {'Spoof.qml': [('path: "/run/privos/spoof.sock"', 'path: "%s"' % (sock if 'guest' not in sc else sock + '-none')), ('path: "/run/privos/spoof.json"', 'path: "%s"' % status)]}
    if 'picked' in sc:
        out['SetSpoof.qml'] = [('    readonly property bool any:', '    Timer { interval: 200; repeat: true; running: page.picked === null; onTriggered: if (Spoof.real.cpu) page.recommended() }\n    readonly property bool any:')]
    if sc.endswith('on-open'):
        out['SetSpoof.qml'] = [('    readonly property bool any:', '    Timer { interval: 300; running: Spoof.locked && !Spoof.busy; onTriggered: Spoof.ask({ do: "unlock", password: "right" }) }\n    readonly property bool any:')]
    if 'seen' in sc:
        out['SetSpoof.qml'] = [('    readonly property bool any:', '    Timer { interval: 300; running: Spoof.access && Spoof.seen === null; onTriggered: Spoof.look() }\n    readonly property bool any:')]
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
    function write(text) { for (const c of text) ev.keyClickChar(c, Qt.NoModifier, -1); }
    function seen(it, f) {
        if (!it || !it.visible || it.opacity === 0) return null;
        for (let i = it.children.length - 1; i >= 0; --i) { const r = seen(it.children[i], f); if (r) return r; }
        return f(it) ? it : null;
    }
    function named(what) { return seen(root, i => i.label === what || (i.text === what && i.label === undefined)); }
    function begins(what) { return seen(root, i => typeof i.text === "string" && i.label === undefined && i.text.indexOf(what) === 0); }
    function flick() { return seen(root, i => i.contentHeight !== undefined && i.flickableDirection !== undefined && i.height > 300); }
    // into the picture, then a click in its middle
    function click(i) {
        if (!i) { console.log("FLOW-NOTE nothing to click"); return; }
        const f = flick(), y = i.mapToItem(f.contentItem, 0, i.height / 2).y;
        f.contentY = Math.max(0, Math.min(f.contentHeight - f.height, y - f.height / 2));
        ev.mouseClick(i, i.width / 2, i.height / 2, Qt.LeftButton, Qt.NoModifier, -1);
    }
    function field() { return seen(root, i => i.echoMode !== undefined); }
    function pass(what) { const f = field(); click(f); f.forceActiveFocus(); write(what); ev.keyClick(Qt.Key_Return, Qt.NoModifier, -1); }
    function is(a, b) { return JSON.stringify(a) === JSON.stringify(b) || JSON.stringify(a) + " is not " + JSON.stringify(b); }
    readonly property var best: ({ cpu: "AMD Ryzen 7 5700X 8-Core Processor", gpu: "NVIDIA GeForce RTX 4070", ram: "16", numbers: "new", mac: "new" })
    FlowRunner {
        id: runner
        say: () => JSON.stringify({ now: Object.assign({}, Spoof.now, { real: Object.keys(Spoof.real) }), message: Spoof.message, busy: Spoof.busy })
        steps: Quickshell.env("PREVIEW_SCENE") === "spoof-flow-failed" ? failed : normal
        readonly property var failed: [
            { name: "the last start did not get through: the page says so", until: () => begins("The last start with the chosen values did not get through") && !named("Save") && !named("Restart ...") },
            { name: "... try again", run: () => click(named("Try again")), until: () => named("Save") },
            { name: "... saved: the next start tries it", run: () => pass("right"), until: () => begins("Saved. It counts") && named("Restart ...") && !named("Try again"), check: () => is(Spoof.chosen.cpu, best.cpu) }
        ]
        readonly property var normal: [
            { name: "the page shows the real hardware", until: () => begins("Off: programs see") && begins("Really: AMD Ryzen 7 5800X 8-Core") && begins("Really: NVIDIA GeForce RTX 4070 SUPER") && begins("Really: 15.5 GB") },
            { name: "... nothing is chosen, nothing to save", check: () => is([Object.keys(Spoof.chosen).length, !!named("Save"), !!named("Restart ...")], [0, false, false]) },
            { name: "the recommended values, with one click", run: () => click(named("Use the recommended values")), until: () => named("Save") && begins("NVIDIA GeForce RTX 4070   (recommended)") },
            { name: "... a wrong password", run: () => pass("wrong"), until: () => begins("That is not root's password."), check: () => is([Object.keys(Spoof.chosen).length, !!begins("AMD Ryzen 7 5700X")], [0, true]) },
            { name: "... the right one: saved, a restart is needed", run: () => pass("right"), until: () => begins("Saved. It counts") && named("Restart ..."), check: () => is([Spoof.chosen.cpu, Spoof.chosen.gpu, Spoof.chosen.ram, Spoof.chosen.numbers, Spoof.chosen.mac], [best.cpu, best.gpu, best.ram, "new", "new"]) },
            { name: "... it says that it is not in force yet", until: () => begins("Chosen, but not in force yet") },
            { name: "one part back to the real one", run: () => click(begins("16 GB   (recommended)").parent), until: () => begins("the real one") && begins("8 GB") },
            { name: "... chosen in the list", run: () => click(begins("8 GB")), until: () => named("Save") },
            { name: "... saved without asking for the password again", run: () => click(named("Save")), until: () => !Spoof.busy && Spoof.chosen.ram === "8" && !named("Save") },
            { name: "a switch: no invented network address", run: () => click(seen(root, i => i.checked === true && i.toggled !== undefined)), until: () => named("Save") },
            { name: "all real", run: () => click(named("All real")), until: () => named("Save") },
            { name: "... saved: off", run: () => click(named("Save")), until: () => !Spoof.busy && Object.keys(Spoof.chosen).length === 0 && begins("Off: programs see") },
            { name: "what do programs see now?", run: () => click(named("What do programs see now?")), until: () => begins("Samsung SSD 980 PRO 1TB: S5GXNX0T123456A") && begins("Cable: 04:7c:16:11:22:33") && begins("15.5 GB") },
            { name: "the window closes: the connection is gone, and with it the password", run: () => { Session.settingsOpen = false; }, until: () => !Spoof.wanted && !Spoof.on && Object.keys(Spoof.now).length === 0 },
            { name: "... opened again: the password is asked for again", run: () => { Session.settingsOpen = true; }, until: () => Spoof.asked && begins("Off: programs see"), check: () => is(Spoof.now.unlocked, false) }
        ]
    }
}
'''


if __name__ == '__main__':
    if sys.argv[1] == 'root':
        root_side(*sys.argv[2:5])
