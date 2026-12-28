"""Settings > Updates > Browser and apps for shellpreview.py: pictures, and a scripted run (newapps-flow). A stand-in plays the root side (branding/zenup/zenup has
its own test: zenuptest.py) and the helper for the apps (appstest.py).

    python3 -I newappspreview.py root SOCKET FOLDER SCENE

Scenes: settings-updates-apps (everything is new), -load (a browser is being loaded), -wait (it is ready, and the old one runs), -held (an app waits for a yes),
-refused (a new browser does not work), -off, -fresh (nothing was ever looked for), -guest (the Private session); apps-updates-held: the Apps window. Use a high window
for the settings (--size 1280x1700)"""
import json
import os
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MB = 1 << 20
FLATPAK = r'''#!/usr/bin/python3 -I
import json, os, sys, time
d = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
open(d + '/asked', 'a').write(' '.join(sys.argv[1:]) + '\n')
if sys.argv[1:2] != ['auto']:
    sys.exit(1)
plan = json.load(open(d + '/plan')) if os.path.exists(d + '/plan') else None
if plan:
    time.sleep(0.6)
    p = os.environ['XDG_STATE_HOME'] + '/privos'
    os.makedirs(p, exist_ok=True)
    json.dump(plan['state'], open(p + '/app-updates.json', 'w'))
    print(json.dumps(plan['said']))
'''
BUSCTL = '#!/bin/sh\necho "${11} | ${12}" >> "$(dirname "$(dirname "$0")")/said"\n'


def held(name='Sound Mixer', app='org.example.SoundMixer'):
    return {'id': app, 'ref': 'app/%s/x86_64/stable' % app, 'name': name, 'more': [{'id': 'fs-home', 'level': 'high', 'arg': '', 'mode': 'rw'}, {'id': 'network', 'level': 'medium', 'arg': '', 'mode': ''}]}


def begin(sc):
    """-> what the root side says, what is known about the apps"""
    now, w = int(time.time()), sc.split('-')
    z = {'auto': 'off' not in w, 'image': '1.28b', 'version': '1.28b', 'build': 20261222114315, 'waiting': '', 'before': '', 'left': '', 'since': 0, 'looked': now - 9000, 'error': '', 'bad': '', 'why': '',
         'news': '', 'job': '', 'next': '', 'have': 0, 'size': 0, 'speed': 0}
    a = {'at': now - 9000, 'ok': now - 9000, 'fails': 0, 'error': '', 'held': [], 'names': ['Chess Club', 'Pixel Paint'], 'others': 1, 'updated': now - 90000}
    if 'load' in w:
        z.update(job='get', next='1.29b', have=43 * MB, size=111 * MB, speed=1310000)
    if 'wait' in w:
        z.update(waiting='1.29b', before='1.28b', news='1.29b')
    if 'held' in w:
        z.update(version='1.29b', before='1.28b', news='1.29b')
        a.update(held=[held()])
    if 'refused' in w:
        z.update(bad='1.30b', why='settings', version='1.28b', left='1.29b', error='no-net')
        a.update(error='flathub: error: Unable to load summary from remote flathub')
    if 'fresh' in w:
        z.update(looked=0)
        a = None
    return z, a


WRITING = threading.Lock()                                     # (two threads write the same file)


def put(path, o):
    with WRITING:
        with open(path + '.new', 'w') as f:
            json.dump(o, f)
        os.replace(path + '.new', path)


def root_side(path, folder, sc):
    for n in ('said', 'asked', 'plan', 'zenup.json'):
        if os.path.exists(folder + '/' + n):
            os.unlink(folder + '/' + n)
    for n, text in (('privos-flatpak', FLATPAK), ('busctl', BUSCTL)):
        with open(folder + '/bin/' + n, 'w') as f:
            f.write(text)
        os.chmod(folder + '/bin/' + n, 0o755)
    z, a = begin(sc)
    says = folder + '/zenup.json'
    if a:
        os.makedirs(os.environ['XDG_STATE_HOME'] + '/privos', exist_ok=True)
        put(os.environ['XDG_STATE_HOME'] + '/privos/app-updates.json', a)
    if 'flow' in sc:
        now = int(time.time())
        put(folder + '/plan', {'state': {'at': now, 'ok': now, 'fails': 0, 'error': '', 'held': [held()], 'names': ['Chess Club'], 'others': 0, 'updated': now}, 'said': {'updated': ['Chess Club'], 'held': ['Sound Mixer']}})
    put(says, z)
    door = socket.socket(socket.AF_UNIX)
    door.bind(path)
    door.listen(4)

    def look():
        for more, wait in ((dict(job='look'), 0.7), (dict(job='get', next='1.29b', size=111 * MB, have=20 * MB, speed=2000000), 0.7), (dict(have=90 * MB), 0.7), (dict(job='check'), 0.7),
                           (dict(job='', next='', have=0, size=0, speed=0, waiting='1.29b', before='1.28b', news='1.29b', looked=int(time.time())), 0)):
            z.update(more)
            put(says, z)
            time.sleep(wait)

    def serve(conn):
        for line in conn.makefile('r'):
            q = json.loads(line)
            if q['do'] == 'look':
                threading.Thread(target=look, daemon=True).start()
            elif q['do'] == 'auto':
                z['auto'] = q['on']
            elif q['do'] == 'back':
                z.update(waiting='', version='1.28b', before='', left='1.29b')
            elif q['do'] == 'forward':
                z.update(waiting='', version='1.29b', before='1.28b', left='')
            put(says, z)
            conn.sendall(b'{"ok": true}\n')
        conn.close()
    while True:
        threading.Thread(target=serve, args=(door.accept()[0],), daemon=True).start()


def patches(sc, sock, _status):
    return {'AppUpdates.qml': [('path: "/run/privos/zenup.sock"', 'path: "%s"' % sock), ('path: "/run/privos/zenup.json"', 'path: "%s/zenup.json"' % os.path.dirname(sock))]}


FLOW = r'''import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
Item {
    id: root
    anchors.fill: parent
    Rectangle { anchors.fill: parent; color: Theme.bg }
    SettingsView { id: view; anchors.fill: parent }
    TestEvent { id: ev }
    readonly property string dir: Quickshell.env("PREVIEW_ROOT")
    property string said: ""
    property string asked: ""
    property real since: 0
    Timer { interval: 300; repeat: true; running: true; onTriggered: { one.running = true; two.running = true; } }
    Process { id: one; command: ["cat", root.dir + "/said"]; stdout: StdioCollector { onStreamFinished: root.said = text } }
    Process { id: two; command: ["cat", root.dir + "/asked"]; stdout: StdioCollector { onStreamFinished: root.asked = text } }
    function seen(it, f) {
        if (!it || !it.visible || it.opacity === 0) return null;
        for (let i = it.children.length - 1; i >= 0; --i) { const r = seen(it.children[i], f); if (r) return r; }
        return f(it) ? it : null;
    }
    readonly property var card: seen(root, i => i.title === "Browser and apps" && i.content !== undefined)
    function named(what) { return seen(card, i => i.label === what || (i.text === what && i.label === undefined)); }
    function begins(what) { return seen(card, i => typeof i.text === "string" && i.label === undefined && i.text.indexOf(what) === 0); }
    function flick() { return seen(root, i => i.contentHeight !== undefined && i.flickableDirection !== undefined && i.height > 300); }
    function click(i) {
        if (!i) { console.log("FLOW-NOTE nothing to click"); return; }
        const f = flick(), y = i.mapToItem(f.contentItem, 0, i.height / 2).y;
        f.contentY = Math.max(0, Math.min(f.contentHeight - f.height, y - f.height / 2));
        ev.mouseClick(i, i.width / 2, i.height / 2, Qt.LeftButton, Qt.NoModifier, -1);
    }
    function sw() { return seen(card, i => i.checked !== undefined && i.toggled !== undefined); }
    function is(a, b) { return JSON.stringify(a) === JSON.stringify(b) || JSON.stringify(a) + " is not " + JSON.stringify(b); }
    function times(text, what) { return text.split(what).length - 1; }
    FlowRunner {
        id: runner
        say: () => JSON.stringify({ zen: AppUpdates.zen, apps: AppUpdates.apps, said: root.said, asked: root.asked })
        steps: [
            { name: "the card says what is there, and that it comes by itself", until: () => begins("Browser: Zen 1.28b") && begins("Last time: "), check: () => is([sw().checked, !!named("Back to 1.28b"), root.said, root.asked], [true, false, "", ""]) },
            { name: "look now: both are asked at once", run: () => click(named("Look now")), until: () => begins("Looking ...") !== null && root.asked !== "", check: () => is(root.asked, "auto --now\n") },
            { name: "... the browser is loaded, and one sees how far it is", until: () => begins("Zen 1.29b is being loaded.") && begins("20 MB / 111 MB   2.0 MB/s") },
            { name: "... it is tried", until: () => begins("Zen 1.29b is being tried") },
            { name: "... it is ready", until: () => begins("Zen 1.29b is ready. Close the browser and start it again to use it.") && named("Back to 1.28b") },
            { name: "the apps: what was updated, and what waits", until: () => begins("Waiting for your yes: Sound Mixer") && seen(card, i => typeof i.text === "string" && i.text.indexOf(": Chess Club") > 0) },
            { name: "notes: the browser, the apps, and the one that waits", until: () => times(root.said, "\n") === 3, check: () => is([times(root.said, "Zen 1.29b is here"), times(root.said, "Chess Club. The new versions"), times(root.said, "Waiting for your yes: Sound Mixer")], [1, 1, 1]) },
            { name: "back to the version before", run: () => click(named("Back to 1.28b")), until: () => begins("Browser: Zen 1.28b") && named("Use 1.29b again") && !named("Back to 1.28b") },
            { name: "... and forward again", run: () => click(named("Use 1.29b again")), until: () => begins("Browser: Zen 1.29b") && !named("Use 1.29b again") },
            { name: "switched off", run: () => click(sw()), until: () => AppUpdates.zen.auto === false, check: () => is(sw().checked, false) },
            { name: "... and on", run: () => click(sw()), until: () => sw().checked === true },
            { name: "an app that waits: the Apps window shows it", run: () => click(named("Show")), until: () => Session.appsOpen && Session.appsPage === "updates" },
            { name: "... when that window has updated it, it does not wait any more", run: () => AppUpdates.updated("app/org.example.SoundMixer/x86_64/stable"), until: () => !begins("Waiting for your yes"), check: () => is(AppUpdates.held.length, 0) },
            { name: "nothing is said twice", run: () => { root.since = Date.now(); AppUpdates.ask({ do: "auto", on: true }); }, until: () => Date.now() - root.since > 4500, check: () => is(times(root.said, "\n"), 3) }
        ]
    }
}
'''


if __name__ == '__main__':
    if sys.argv[1] == 'root':
        root_side(*sys.argv[2:5])
