"""The windows "Photos from the phone" and "Send over Tor" (branding/shell/PhoneView.qml, SendView.qml) and the right-click menu of Files, for shellpreview.py:
pictures with made-up lines of the programs behind them, and a scripted run (share-flow) with the real programs (branding/share). Only the root side is a
stand-in that hands out sockets of 127.0.0.1, the phone and the friend are this file, and there is no box around the programs (tools/sharetest.py has all of that).

    python3 -I sharepreview.py root SOCKET          the stand-in for the root side
    python3 -I sharepreview.py phone URL [FILE...]  the phone: opens the page, sends the files. --half: only the first piece of each, then it waits
    python3 -I sharepreview.py friend URL [NAME]    the friend: opens the page and loads NAME, or everything on it
    python3 -I sharepreview.py say SCENARIO         the lines of a picture"""
import base64
import http.client
import json
import os
import re
import socket
import struct
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SHARE = os.path.normpath(os.path.join(HERE, '..', 'branding', 'share'))
FILES = os.path.normpath(os.path.join(HERE, '..', 'branding', 'files'))
PART = 1 << 20


def root_side(path):
    names = {}

    def serve(conn):
        op = json.loads(conn.recv(4096).split(b'\n')[0])['op']
        s = socket.create_server(('127.0.0.1', 0))
        port = s.getsockname()[1]
        out = {'ok': True, 'address': '127.0.0.1', 'port': port, 'wifi': True} if op == 'lan' else {'ok': True, 'address': '127.0.0.1:%d' % port}
        socket.send_fds(conn, [(json.dumps(out) + '\n').encode()], [s.fileno()])
        names[conn] = s
        if op == 'onion':
            time.sleep(0.6)
            conn.sendall(b'{"event": "published"}\n')
        while conn.recv(4096):
            pass
        s.close()
        conn.close()
    door = socket.socket(socket.AF_UNIX)
    door.bind(path)
    door.listen(8)
    while True:
        threading.Thread(target=serve, args=(door.accept()[0],), daemon=True).start()


def phone(url, files):
    sys.path.insert(0, SHARE)
    import seal
    half = '--half' in files
    base, _, key = url.partition('#')
    key = base64.urlsafe_b64decode(key + '=')
    host, _, way = base[7:].partition('/')
    c = http.client.HTTPConnection(host, timeout=60)

    def post(tag, n, data):
        no = tag + struct.pack('<I', n)
        c.request('POST', '/' + way, no + seal.seal(key, no, data))
        r = c.getresponse()
        r.read()
        return r.status
    out = [post(os.urandom(8), 0, json.dumps({'hello': 'Android'}).encode())]
    for name in files:
        if name == '--half':
            continue
        tag, data = os.urandom(8), open(name, 'rb').read()
        out.append(post(tag, 0, json.dumps({'name': os.path.basename(name), 'size': len(data), 'time': 1767225600000}).encode()))
        for i in range(0, PART if half else len(data), PART):
            out.append(post(tag, i // PART + 1, data[i:i + PART]))
        if half:
            time.sleep(20)
    return ' '.join(str(s) for s in out)


def friend(url, name=''):
    host, _, way = url[7:].partition('/')
    c = http.client.HTTPConnection(host, timeout=30)

    def get(path):
        c.request('GET', path)
        r = c.getresponse()
        return r.status, r.read()
    status, page = get('/' + way)
    out = [str(status)]
    for link in re.findall(r'href="(/[^"]+)"', page.decode()):
        if name in link and (name or '/all/' not in link):
            status, data = get(link)
            out.append('%d %s %d' % (status, link.rpartition('/')[2], len(data)))
    return '; '.join(out)


def say(sc):
    sys.path.insert(0, FILES)
    from privos_files.qr import encode
    def out(**e):
        print(json.dumps(e), flush=True)
    if sc.startswith('share-phone'):
        if sc == 'share-phone-off':
            out(event='end', why='no-network')
            return
        url = 'http://192.168.1.20:41873/k3v9qmzt#' + base64.urlsafe_b64encode(bytes(range(7, 39))).decode().rstrip('=')
        rows = encode(url)
        out(event='ready', url=url, wifi=sc != 'share-phone-cable', rows=[r if isinstance(r, str) else ''.join('1' if x else '0' for x in r) for r in rows])
        if sc in ('share-phone-here', 'share-phone-vault'):
            out(event='phone', kind='iPhone')
            for n, (name, size) in enumerate((('IMG_4471.jpg', 3400000), ('IMG_4472.jpg', 2900000), ('IMG_4475.jpg', 4100000), ('a file with a name that is so long that it does not fit into its line.pdf', 180000), ('IMG_4480.mov', 214000000), ('IMG_4481.jpg', 3700000)), 1):
                out(event='file', n=n, name=name, size=size)
                if n == 4:
                    out(event='failed', n=n, why='stopped')
                elif n >= 5:
                    out(event='progress', n=n, got=size * (0.62 if n == 5 else 0.2))
                else:
                    out(event='done', n=n, name=name, path='/home/user/Pictures/' + name)
        sys.stdin.read()
        return
    out(event='items', items=[{'name': 'holiday', 'size': 740000000, 'dir': True, 'files': 214}, {'name': 'plan.pdf', 'size': 1200000, 'dir': False, 'files': 1}], size=741200000, left=2 if sc == 'share-send' else 0)
    if sc == 'share-send-off':
        out(event='end', why='no-tor')
        return
    out(event='ready', url='http://' + (base64.b32encode(bytes(range(35))).decode().lower() + 'd') + '.onion/h2m5x7qzk4tw9rbc')
    if sc != 'share-send':
        out(event='published')
        out(event='visit')
        out(event='load', id=1, name='plan.pdf', size=1200000, at=0)
        out(event='loaded', id=1)
        out(event='load', id=2, name='holiday.zip', size=740000000, at=0)
        out(event='progress', id=2, at=267000000)
    if sc == 'share-send-over':
        out(event='loaded', id=2)
        out(event='end', why='once')
    sys.stdin.read()


# ------------------------------------------------------------------------------------------------------- for shellpreview.py
def content(sc):
    """-> what the scene shows"""
    bg = '        Bar { width: parent.width }\n'
    win = '''        Rectangle {
            anchors.centerIn: parent
            width: %d; height: %d
            color: Theme.bg
            border.color: Theme.line
            %s
        }
'''
    said = 'command: ["python3", "-I", "%s", "say", "%s"]' % (os.path.abspath(__file__), sc)
    if sc == 'share-flow':
        return '        ShareFlow { anchors.fill: parent }\n'
    if sc.startswith('share-phone'):
        where = 'area: "vault"; path: "/Photos"' if sc == 'share-phone-vault' else 'path: Sharing.home() + "/Pictures"'
        return bg + win % (760, 500, 'PhoneView { anchors.fill: parent; %s; %s }' % (where, said))
    return bg + win % (780, 460, 'SendView { anchors.fill: parent; paths: []; %s%s }' % ('once: true; ' if sc == 'share-send-over' else '', said))


def patches(sc):
    out = {}
    if sc.startswith('share-'):
        if sc != 'share-flow':
            out['Sharing.qml'] = [('readonly property bool busy: phone !== null || sends.length > 0', 'readonly property bool busy: true')]
        if sc == 'share-phone-vault':
            out['Vault.qml'] = [('readonly property bool open: files.vaultOpen', 'readonly property bool open: true')]
    if sc in ('files-menu', 'files-menu-empty'):
        chosen = 'view.store.selected = [view.store.join(view.store.path, "notes.txt")]; ' if sc == 'files-menu' else ''
        where = '520, 300' if sc == 'files-menu' else '620, 560'
        out['FilesView.qml'] = [('    focus: true\n    Component.onCompleted: view.store.begin() ', '    focus: true\n    Timer { interval: 2500; running: true; onTriggered: { %smenu.open(Qt.point(%s)); menu.step(1); menu.step(1); } }\n'
                                 '    Component.onCompleted: view.store.begin() ' % (chosen, where))]
    return out


FLOW = r'''import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
Item {
    id: root
    readonly property var s: Vault.store
    readonly property string home: "@HOME@"
    property string said: ""                   // what the phone or the friend printed
    property var asked: null
    property string old: ""
    readonly property var pv: windows.phoneWindow.item?.view ?? null
    readonly property var sv: windows.sendWindows.instances.length > 0 ? windows.sendWindows.instances[0].view : null

    Rectangle { anchors.fill: parent; color: Theme.bg }
    FilesView { id: page; anchors.fill: parent; store: Vault.store }
    ShareWindows { id: windows }

    Process { id: other; stdout: StdioCollector { onStreamFinished: root.said = text.trim() || "nothing" } }
    function run(who, url, args) { said = ""; other.running = false; other.command = ["python3", "-I", "@SELF@", who, url].concat(args ?? []); other.running = true; }
    Process { id: half }
    function begun(url, file) { half.command = ["python3", "-I", "@SELF@", "phone", url, "--half", file]; half.running = true; }

    TestEvent { id: ev }
    function key(k, mods) { ev.keyClick(k, mods ?? Qt.NoModifier, -1); }
    function ask(cmd, params) { asked = null; s.request(cmd, params, (ok, d) => { root.asked = { ok: ok, d: d }; }); }
    function seen(it, f) {
        if (!it || !it.visible || it.opacity === 0) return null;
        for (let i = it.children.length - 1; i >= 0; --i) { const r = seen(it.children[i], f); if (r) return r; }
        return f(it) ? it : null;
    }
    function named(what, where) { return seen(where ?? root, i => (i.label === what || (i.text === what && i.label === undefined)) && i.enabled); }
    function starts(what, where) { return seen(where ?? root, i => i.label === undefined && String(i.text).startsWith(what)); }
    function icon(what) { return seen(root, i => i.icon === what && i.enabled); }
    function click(i, button) {
        if (!i) { console.log("FLOW-NOTE nothing to click"); return; }
        ev.mouseClick(i, i.width / 2, i.height / 2, button ?? Qt.LeftButton, Qt.NoModifier, -1);
    }
    function is(a, b) { return JSON.stringify(a) === JSON.stringify(b) || JSON.stringify(a) + " is not " + JSON.stringify(b); }
    function names() { return s.rows.map(r => r.name); }
    function there(dir) { return s.loaded && !s.listing && s.path === dir; }
    function file(name) { return seen(root, i => i.modelData !== undefined && i.modelData.name === name && i.found !== undefined); }

    FlowRunner {
        say: () => JSON.stringify({ path: root.s.path, names: root.names(), notice: root.s.notice, phone: root.pv ? [root.pv.url, root.pv.why, root.pv.came, root.pv.here, root.pv.taking] : null, send: root.sv ? [root.sv.url, root.sv.why, root.sv.known] : null, said: root.said })
        steps: [
            { name: "(Files)", until: () => there(home + "/Documents") },
            { name: "the button of Files: the photos go into the folder that is shown", run: () => { s.go("open", home + "/Pictures"); }, until: () => there(home + "/Pictures") },
            { name: "... a window with the code", run: () => click(icon(Sharing.iconPhone)), until: () => pv && pv.url !== "", check: () => is([pv.area, pv.path, pv.rows.length > 20, pv.why, pv.here], ["open", home + "/Pictures", true, "", false]) },
            { name: "... it says what to do", check: () => (named("Point its camera at the code and open the page.", pv) && starts("They go to ~/Pictures", pv)) ? true : "?" },
            { name: "the phone opens the page", run: () => run("phone", pv.url), until: () => pv.here && said !== "", check: () => (starts("Android is connected", pv) && said === "200") || said },
            { name: "a photo and a text arrive", run: () => run("phone", pv.url, [home + "/Pictures/lake.png", home + "/Documents/notes.txt"]), until: () => pv.came === 2 && said !== "",
              check: () => (named("2 files have arrived.", pv) && named("lake (2).png", pv) && named("notes.txt", pv) && said === "200 200 200 200 200") || said },
            { name: "... Files shows them by itself", until: () => names().indexOf("lake (2).png") >= 0 && names().indexOf("notes.txt") >= 0 },
            { name: "Show in Files goes to the last one", run: () => { s.go("open", home + "/Downloads"); click(named("Show in Files", pv)); }, until: () => there(home + "/Pictures") && s.selected.length === 1, check: () => is(s.selected, [home + "/Pictures/notes.txt"]) },
            { name: "asked for another folder: the same window with a new code", run: () => { old = pv.url; Sharing.askPhone("open", home + "/Documents/Letters"); }, until: () => pv.url !== "" && pv.url !== old, check: () => is([pv.path, pv.why], [home + "/Documents/Letters", ""]) },
            { name: "... the old code leads nowhere", run: () => run("phone", old), until: () => said !== "", check: () => is(said, "nothing") },
            { name: "the home folder itself is not for that: Pictures", run: () => { old = pv.url; Sharing.askPhone("open", home); }, until: () => pv.url !== "" && pv.url !== old, check: () => is(pv.path, home + "/Pictures") },
            { name: "something is on its way: the folder stays", run: () => { old = pv.url; begun(pv.url, home + "/Downloads/large.bin"); }, until: () => pv.under() },
            { name: "... (asked)", run: () => Sharing.askPhone("open", home + "/Documents"), check: () => is([pv.path, pv.url, Sharing.phone.path], [home + "/Pictures", old, home + "/Pictures"]) },
            { name: "... it can be seen in the folder, as a hidden file", run: () => { s.showHidden = true; s.refresh(); }, until: () => names().some(n => n.startsWith(".privos-phone-")) },
            { name: "the window is closed in the middle: it goes away", run: () => click(seen(pv, i => i.icon === FilesText.iconClose)), until: () => Sharing.phone === null && pv === null },
            { name: "... and leaves nothing half behind", run: () => s.refresh(), until: () => !s.listing, check: () => names().some(n => n.startsWith(".privos-phone-")) ? names().join() : true },
            // ---- into the vault
            { name: "(the vault)", run: () => { half.running = false; s.showHidden = false; s.goVault(); s.unlock("@PASSWORD@", false); }, until: () => Vault.open && s.loaded },
            { name: "photos can go straight into the vault", run: () => { s.go("vault", "/Photos"); Sharing.askPhone("vault", "/Photos"); }, until: () => pv && pv.url !== "", check: () => (is([pv.area, pv.path], ["vault", "/Photos"]) === true && starts("They go into the vault: /Photos", pv)) ? true : "?" },
            { name: "... they do", run: () => run("phone", pv.url, [home + "/Pictures/lake.png", home + "/Pictures/sunset.png"]), until: () => pv.came === 2 && said !== "", check: () => is(said, "200 200 200 200 200") },
            { name: "... Files shows them there", until: () => names().indexOf("lake.png") >= 0 && names().indexOf("sunset.png") >= 0 },
            { name: "... nothing stays outside", run: () => ask("list", { area: "open", path: pv.stop }), until: () => asked !== null, check: () => is([asked.ok, asked.ok ? asked.d.entries.length : asked.d], [true, 0]) },
            { name: "the vault is locked: the door is shut", run: () => { old = pv.url; s.lockVault(""); }, until: () => pv.why === "vault" && starts("The vault was locked.", pv), check: () => named("New code", pv) ? "a new code is offered" : true },
            { name: "... (nobody can send)", run: () => run("phone", old), until: () => said !== "", check: () => is(said, "nothing") },
            { name: "... open again: a new code", run: () => s.unlock("@PASSWORD@", false), until: () => Vault.open && named("New code", pv) },
            { name: "... (made)", run: () => click(named("New code", pv)), until: () => pv.url !== "" && pv.url !== old && pv.why === "" },
            { name: "... (closed)", run: () => pv.leave(), until: () => Sharing.phone === null && pv === null },
            // ---- the menu, and files for a friend
            { name: "a right click in the vault: sending is not for what is encrypted", run: () => { s.go("vault", "/Letters"); }, until: () => s.loaded && file("to-the-bank.txt") },
            { name: "... (the menu)", run: () => click(file("to-the-bank.txt"), Qt.RightButton), until: () => named("Send over Tor") && named("Rename"), check: () => is(s.selected, ["/Letters/to-the-bank.txt"]) },
            { name: "... it says why not", run: () => click(named("Send over Tor")), until: () => s.notice !== "", check: () => (s.notice.startsWith("What is in the vault stays encrypted.") && Sharing.sends.length === 0 && !named("Send over Tor")) || s.notice },
            { name: "a right click on nothing: the menu of the folder", run: () => s.go("open", home + "/Documents"), until: () => there(home + "/Documents") },
            { name: "... (the menu)", run: () => { const l = seen(root, i => i.ask !== undefined && i.rows !== undefined); ev.mouseClick(l, l.width / 2, l.height - 6, Qt.RightButton, Qt.NoModifier, -1); }, until: () => named("Photos from the phone"), check: () => (named("New folder") && !named("Send over Tor") && s.selected.length === 0) ? true : "?" },
            { name: "... Esc closes it, and the list has the keys again", run: () => { key(Qt.Key_Escape); key(Qt.Key_Down); }, check: () => (!named("Photos from the phone") && s.selected.length === 1) || JSON.stringify(s.selected) },
            { name: "the Menu key: the arrows and Enter work in it", run: () => { s.selected = [home + "/Documents/notes.txt", home + "/Documents/Letters"]; key(Qt.Key_Menu); key(Qt.Key_Down); }, check: () => (named("Send over Tor") && !named("Rename") && !named("Open", seen(root, i => i.use !== undefined))) ? true : "?" },
            { name: "... send both", run: () => key(Qt.Key_Return), until: () => sv && sv.url !== "", check: () => is([sv.items.map(i => i.name).sort(), sv.known, named("Send over Tor", sv) !== null], [["Letters", "notes.txt"], false, true]) },
            { name: "... the link is known", until: () => sv.known, check: () => starts("The link works.", sv) ? true : "?" },
            { name: "a friend loads the text", run: () => run("friend", sv.url, ["notes.txt"]), until: () => said !== "" && seen(sv, i => i.now === "done"), check: () => (/^200; 200 notes.txt [0-9]+$/.test(said) && sv.visited && named("Somebody has opened the link.", sv)) ? true : said },
            { name: "only once: the link stays until everything was loaded", run: () => click(seen(sv, i => i.checked === false)), until: () => sv.once },
            { name: "... it was", run: () => run("friend", sv.url), until: () => said !== "" && sv.why !== "", check: () => (sv.why === "once" && starts("Everything was loaded.", sv) && /200 Letters.zip/.test(said)) ? true : said + " " + sv.why },
            { name: "... nothing new can be loaded", run: () => run("friend", sv.url), until: () => said !== "", check: () => is(said, "404") },
            { name: "... Close", run: () => click(named("Close", sv)), until: () => Sharing.sends.length === 0 && sv === null, check: () => Sharing.busy === false },
            { name: "a file that is not there", run: () => Sharing.send([home + "/nothing"]), until: () => sv && sv.why !== "", check: () => starts("One of the files cannot be read.", sv) ? true : sv.why },
            { name: "four windows at the most", run: () => { for (let i = 0; i < 6; ++i) Sharing.send([home + "/Documents/notes.txt"]); }, check: () => is(Sharing.sends.length, 4) },
            { name: "... each has a link of its own", until: () => windows.sendWindows.instances.slice(1).every(w => w.view.url !== ""), check: () => new Set(windows.sendWindows.instances.slice(1).map(w => w.view.url)).size === 3 },
            { name: "... all closed", run: () => { for (const w of windows.sendWindows.instances.slice()) w.view.closed(); }, until: () => Sharing.sends.length === 0 && !Sharing.busy }
        ]
    }
}
'''


def flow_files(root, password):
    """-> {name of a QML file: its text}; and the programs the shell starts"""
    fakes, lib = os.path.join(root, 'bin'), os.path.join(root, 'share')
    if not os.path.exists(lib):
        os.symlink(SHARE, lib)
    if not os.path.exists(os.path.join(root, 'files')):
        os.symlink(FILES, os.path.join(root, 'files'))
    with open(SHARE + '/bin/privos-share', encoding='utf-8') as f:
        front = f.read().replace('LIB = "/usr/lib/privos/share"', 'LIB = "%s"' % SHARE)
    for name, text in (('privos-share', front), ('privos-box', '#!/bin/sh\nwhile [ "$1" != -- ]; do shift; done\nshift\nexec "$@"\n')):
        with open(os.path.join(fakes, name), 'w', encoding='utf-8') as f:
            f.write(text)
        os.chmod(os.path.join(fakes, name), 0o755)
    home = os.path.join(root, 'home')
    with open(home + '/Downloads/large.bin', 'wb') as f:
        f.write(os.urandom(3 * PART))
    text = FLOW
    for k, v in (('@HOME@', home), ('@SELF@', os.path.abspath(__file__)), ('@PASSWORD@', password)):
        text = text.replace(k, v)
    return {'ShareFlow.qml': text}


if __name__ == '__main__':
    what, args = sys.argv[1], sys.argv[2:]
    if what == 'root':
        root_side(args[0])
    elif what == 'say':
        say(args[0])
    else:
        try:
            print(phone(args[0], args[1:]) if what == 'phone' else friend(*args))
        except (OSError, http.client.HTTPException):
            pass
