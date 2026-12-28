#!/usr/bin/env python3
"""Where the screens stand (branding/shell/places.js), on the host, without a VM and without a window: a small model of Hyprland (how it places screens,
which rules it keeps) goes through what happens on a desk: screens are unplugged, sleep and wake up, are switched off in Settings, arranged by hand in
hyprland.lua. The real thing with virtual monitors is screenstest.py.

    python3 -I tools/placestest.py            exit code 1 when a check failed; needs qml6 (or qml) of Qt 6, which only runs the JavaScript here"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SHELL = os.path.join(HERE, '..', 'branding', 'shell')

TESTS = r"""
let failed = 0, count = 0;
function check(what, ok, extra) {
    count += 1;
    if (!ok) { failed += 1; console.log("FAILED " + what + "  " + JSON.stringify(extra)); }
}

// ---- a model of Hyprland: the screens in the order in which they were plugged in, rules by name, "auto" places from left to right
const TYPES = { "DP-1": [1920, 1080], "HDMI-A-1": [2560, 1440], "DP-2": [1280, 1024], "HDMI-A-2": [3840, 2160], "eDP-1": [1920, 1200], "L": [1920, 1080], "M": [1920, 1080], "R": [1920, 1080] };
// screens that say who they are and what they can show
const KINDS = {
    big: { description: "Acme Big 27 B001", availableModes: ["2560x1440@59.95Hz", "2560x1440@144.00Hz", "1920x1080@60.00Hz", "1024x768@60.00Hz"] },
    small: { description: "Acme Small 19 S001", availableModes: ["1280x1024@60.02Hz", "1280x1024@75.03Hz", "1024x768@60.00Hz"] },
    hd: { description: "Acme HD 24 H001", availableModes: ["1920x1080@60.00Hz", "1920x1080@143.98Hz", "1280x720@60.00Hz"] },
    mute: { description: "", availableModes: ["1024x768@60.00Hz", "800x600@60.32Hz"] }                  // its data did not arrive
};
class Desk {
    constructor(file, ...names) {                                    // file: the rules of the configuration files { name: {...} }
        this.file = file; this.saved = null; this.mem = { known: {}, forced: "", names: "" };
        this.rules = Object.assign({}, file); this.list = []; this.nr = 0; this.said = [];
        for (const n of names) this.add(n);
        this.arrange(); this.look();
    }
    add(n) {                                                         // "DP-1", or "DP-1 big": one of KINDS is plugged in there
        const ids = this.list.map(m => m.id); let id = 0; while (ids.indexOf(id) >= 0) id++;
        const [name, kind] = n.split(" ");
        this.list.push(Object.assign({ name: name, id: id, width: TYPES[name][0], height: TYPES[name][1], refreshRate: 59.999, scale: 1, transform: 0, x: 0, y: 0, disabled: false, mirrorOf: "none" },
                                     kind ? KINDS[kind] : {}));
    }
    arrange() {
        let right = 0;
        for (const m of this.list) {
            const r = this.rules[m.name] || {};
            m.disabled = r.enabled === false; m.scale = r.scale || 1; m.transform = r.transform || 0;
            if (!m.disabled) {                                        // a mode in a rule is forced on the screen, also one that it does not have
                const mode = Places.parts(r.mode) || (m.availableModes ? Places.parts(m.availableModes[0]) : [TYPES[m.name][0], TYPES[m.name][1], 59.999]);
                m.width = mode[0]; m.height = mode[1]; m.refreshRate = mode[2];
            }
            const of = this.list.filter(o => o.name === r.mirror && !(this.rules[o.name] || {}).disabled)[0];
            m.mirrorOf = r.mirror && of ? String(of.id) : "none";
        }
        const size = m => Places.logical(m.width, m.height, m.scale, m.transform);
        const on = this.list.filter(m => !m.disabled);
        for (const m of on) { const r = this.rules[m.name]; if (m.mirrorOf !== "none") { m.x = 0; m.y = 0; } else if (r && r.x !== undefined) { m.x = r.x; m.y = r.y; right = Math.max(right, m.x + size(m)[0]); } }
        for (const m of on) { const r = this.rules[m.name]; if (m.mirrorOf === "none" && !(r && r.x !== undefined)) { m.x = right; m.y = 0; right += size(m)[0]; } }
        for (const m of this.list) if (m.disabled) { m.x = 0; m.y = 0; }
    }
    // what MonitorKeeper.qml does, until nothing is left to say
    look(fresh) {
        for (let i = 0; i < 6; ++i) {
            const all = this.list.length > 0 ? this.list : [{ name: "FALLBACK", id: 9, width: 1920, height: 1080, refreshRate: 60, scale: 1, transform: 0, x: 0, y: 0, disabled: false, mirrorOf: "none" }];
            const p = Places.plan(JSON.parse(JSON.stringify(all)), this.saved, this.mem, fresh === true && i === 0);
            this.mem = p.mem;
            const n = Object.keys(p.rules);
            if (n.length === 0) { this.rounds = i; return; }
            this.said.push(p.rules);
            for (const k of n) this.rules[k] = p.rules[k];
            this.arrange();
        }
        check("it comes to rest", false, [this.at(), this.said.slice(-2)]);
    }
    pull(...names) { this.list = this.list.filter(m => names.indexOf(m.name) < 0); this.arrange(); this.look(); return this; }
    plug(...names) { for (const n of names) { this.add(n); this.arrange(); this.look(); } return this; }
    // hyprland.lua and hypr-user.lua are read: a screen that is off in Settings is on while no other one is plugged in (HyprConf.savedMonitors)
    read() {
        const saved = this.saved || {}, out = n => saved[n] && saved[n].enabled === false;
        const alone = this.list.length > 0 && this.list.every(m => out(m.name));
        this.rules = Object.assign({}, this.file);
        for (const n of Object.keys(saved)) if (!(alone && out(n))) this.rules[n] = saved[n];
        for (const m of this.list) {                                  // ... and one that says that it does not have the saved resolution gets its own
            const r = this.rules[m.name], mode = r && Places.parts(r.mode);
            if (saved[m.name] && mode && m.description && !m.availableModes.some(a => a.indexOf(mode[0] + "x" + mode[1] + "@") === 0)) this.rules[m.name] = Object.assign({}, r, { mode: "preferred", scale: 1 });
        }
        this.arrange();
    }
    reload() { this.read(); this.look(true); return this; }
    login(...names) { this.list = []; this.nr = 0; this.mem = { known: {}, forced: "", names: "" }; this.said = []; for (const n of names) this.add(n); this.read(); this.first = this.at(); this.begin = JSON.parse(JSON.stringify(this.list)); this.look(); return this; }
    settings(cfg) { this.saved = Object.assign({}, this.saved || {}, cfg); Object.assign(this.rules, Places.closed(cfg, this.list)); this.arrange(); this.look(); return this; }
    at() { const o = {}; for (const m of this.list) if (!m.disabled) o[m.name] = [m.x, m.y]; return o; }
}
function is(what, desk, want) {
    const at = desk.at(), a = JSON.stringify(Object.keys(at).sort().map(k => [k, at[k]])), b = JSON.stringify(Object.keys(want).sort().map(k => [k, want[k]]));
    check(what, a === b, at);
}
const S = (x, y, more) => Object.assign({ enabled: true, mode: "1920x1080@60.00", x: x, y: y, scale: 1, transform: 0, mirror: "" }, more || {});
const D1 = "DP-1", H1 = "HDMI-A-1", D2 = "DP-2";

// ---- nothing is saved
let d = new Desk({}, D1, H1);
is("two screens: Hyprland's own row", d, { [D1]: [0, 0], [H1]: [1920, 0] });
check("... and nothing is said", d.said.length === 0, d.said);
d.pull(D1);
check("one is gone: nothing is said either", d.said.length === 0, d.said);
d.plug(D1);
is("the left one was off for a moment and is on the left again", d, { [D1]: [0, 0], [H1]: [1920, 0] });
d.said = []; d.pull(D1).plug(D1);
check("the second time Hyprland knows it already", d.said.length === 0, d.said);
d.reload();
is("the configuration is read again: still on the left", d, { [D1]: [0, 0], [H1]: [1920, 0] });
d.pull(D1, H1).plug(H1, D1);
is("both off, the right one comes back first", d, { [D1]: [0, 0], [H1]: [1920, 0] });
d = new Desk({}, D1, H1, D2);
d.pull(H1); is("the middle one of three goes: no hole", d, { [D1]: [0, 0], [D2]: [1920, 0] });
d.reload(); is("... also after the configuration was read again", d, { [D1]: [0, 0], [D2]: [1920, 0] });
d.plug(H1); is("it comes back between them", d, { [D1]: [0, 0], [H1]: [1920, 0], [D2]: [4480, 0] });
d.pull(D1, D2).plug(D2).plug(D1); is("two go and come back in another order", d, { [D1]: [0, 0], [H1]: [1920, 0], [D2]: [4480, 0] });
d = new Desk({}, D1); d.plug(H1); is("a second one is plugged in later: on the right", d, { [D1]: [0, 0], [H1]: [1920, 0] });
check("... without a word", d.said.length === 0, d.said);
d = new Desk({}); check("no screen at all", d.said.length === 0, d.said);
d.plug(D1, H1); is("they come later", d, { [D1]: [0, 0], [H1]: [1920, 0] });

// ---- arranged in hyprland.lua
d = new Desk({ [D1]: { x: 2560, y: 0 }, [H1]: { x: 0, y: 0 } }, D1, H1);
is("hyprland.lua says: DP-1 on the right", d, { [D1]: [2560, 0], [H1]: [0, 0] });
d.pull(D1).plug(D1).pull(H1).plug(H1).reload();
check("... and nobody contradicts", d.said.length === 0, d.said);
d = new Desk({}, D1, H1);
d.file = { [D1]: { x: 2560, y: 0 }, [H1]: { x: 0, y: 0 } }; d.reload();
is("hyprland.lua is changed while the desktop runs", d, { [D1]: [2560, 0], [H1]: [0, 0] });
d.pull(D1).plug(D1); is("... and that counts from then on", d, { [D1]: [2560, 0], [H1]: [0, 0] });
d.file = { [D1]: { x: 0, y: 1440 }, [H1]: { x: 0, y: 0 } }; d.reload(); is("one below the other", d, { [D1]: [0, 1440], [H1]: [0, 0] });
d = new Desk({ [H1]: { enabled: false } }, D1, H1); check("switched off in hyprland.lua: stays off", d.said.length === 0 && d.at()[H1] === undefined, d.said);
d.pull(D1); check("... unless it is the only one", d.at()[H1] !== undefined, d.at());
d.plug(D1); check("... and off again when the other one is back", d.at()[H1] === undefined && d.at()[D1] !== undefined, d.at());

// ---- arranged in Settings
const three = { L: S(0, 0), M: S(1920, 0), R: S(3840, 0) };
d = new Desk({}, "L", "M", "R"); d.settings(three);
is("three in a row", d, { L: [0, 0], M: [1920, 0], R: [3840, 0] });
d.pull("M"); is("the middle one is unplugged: the right one closes up", d, { L: [0, 0], R: [1920, 0] });
d.plug("M"); is("it comes back, everybody goes home", d, { L: [0, 0], M: [1920, 0], R: [3840, 0] });
d.pull("L"); is("the left one goes: nobody moves", d, { M: [1920, 0], R: [3840, 0] });
d.plug("L"); is("and comes back", d, { L: [0, 0], M: [1920, 0], R: [3840, 0] });
d.settings({ L: S(0, 0), M: S(1920, 0, { enabled: false }), R: S(3840, 0) });
is("the middle one is switched off in Settings", d, { L: [0, 0], R: [1920, 0] });
d.reload(); is("... and the configuration is read again", d, { L: [0, 0], R: [1920, 0] });
d.settings(three); is("switched on again: in the middle", d, { L: [0, 0], M: [1920, 0], R: [3840, 0] });
d.settings({ L: S(0, 0), M: S(1920, 0, { mirror: "L" }), R: S(3840, 0) });
is("the middle one shows the picture of the left one", d, { L: [0, 0], M: [0, 0], R: [1920, 0] });
d.pull("L"); is("the left one goes: the middle one is a screen of its own", d, { M: [1920, 0], R: [3840, 0] });
d.plug("L"); is("and mirrors again when it is back", d, { L: [0, 0], M: [0, 0], R: [1920, 0] });
d = new Desk({}, "L", "M", "R"); d.settings(three); d.saved = Object.assign({}, three); d.reload(); d.plug(D1);
is("a fourth one that nobody knows: on the right", d, { L: [0, 0], M: [1920, 0], R: [3840, 0], [D1]: [5760, 0] });
d.pull("M"); is("... the middle one goes", d, { L: [0, 0], R: [1920, 0], [D1]: [3840, 0] });
d.plug("M"); is("... and comes back", d, { L: [0, 0], M: [1920, 0], R: [3840, 0], [D1]: [5760, 0] });

// ---- the only screen that is left was switched off in Settings
d = new Desk({}, "eDP-1", D1); d.settings({ "eDP-1": S(0, 0, { enabled: false, scale: 1.5 }), [D1]: S(1920, 0) });
check("the laptop's own screen is off", JSON.stringify(Object.keys(d.at())) === '["DP-1"]', d.at());
d.pull(D1); check("the other one is unplugged: the laptop's own comes on", d.at()["eDP-1"] !== undefined && d.list[0].scale === 1.5, d.at());
d.reload(); check("... also after the configuration was read again", d.at()["eDP-1"] !== undefined, d.at());
d.plug(D1); check("the other one is back: off again", JSON.stringify(Object.keys(d.at())) === '["DP-1"]', d.at());
d.pull(D1); d.settings({ "eDP-1": S(0, 0) }); d.plug(D1);
check("switched on in Settings in the meantime: stays on", Object.keys(d.at()).length === 2, d.at());
d = new Desk({}, D1, H1); d.saved = { [D1]: S(0, 0, { enabled: false }), [H1]: S(1920, 0) };
d.login(D1); check("the login with nothing but a screen that is switched off: there is a picture before the shell runs", d.first[D1] !== undefined && d.said.length === 0, [d.first, d.said]);
d.plug(H1); is("... the other one is plugged in: the first one is off again", d, { [H1]: [1920, 0] });
d.login(D1, H1); is("the login with both: it is off", d, { [H1]: [1920, 0] }); check("... without a word", d.said.length === 0, d.said);
d = new Desk({}); d.saved = { L: S(0, 0, { enabled: false }), M: S(1920, 0, { enabled: false }), R: S(3840, 0) };
d.login("L", "M"); is("the login with two that are switched off: both are on", d, { L: [0, 0], M: [1920, 0] });
d.plug("R"); is("... until the third one is there", d, { R: [3840, 0] });

// ---- the settings were made for another screen than the one that is plugged in there now
function shows(what, desk, name, want) {
    const m = desk.list.filter(o => o.name === name)[0], now = m && !m.disabled ? [m.width + "x" + m.height + "@" + Math.round(m.refreshRate), m.scale, m.transform, m.x, m.y] : ["off"];
    check(what, JSON.stringify(now) === JSON.stringify(want), now);
}
const HD = S(0, 0, { mode: "1920x1080@143.98", what: KINDS.hd.description }), BIG = S(1920, 0, { mode: "2560x1440@144.00", scale: 1.25, transform: 1, what: KINDS.big.description });
d = new Desk({}); d.saved = { [D1]: HD, [H1]: BIG };
d.login("DP-1 hd", "HDMI-A-1 big");
shows("the screen that the settings were made for", d, H1, ["2560x1440@144", 1.25, 1, 1920, 0]); check("... without a word", d.said.length === 0, d.said);
d.pull(H1).plug("HDMI-A-1 small"); shows("another one is plugged in there: its own resolution, not turned, not enlarged", d, H1, ["1280x1024@60", 1, 0, 1920, 0]);
shows("... and the first one runs on", d, D1, ["1920x1080@144", 1, 0, 0, 0]);
d.reload(); shows("... also after the configuration was read again", d, H1, ["1280x1024@60", 1, 0, 1920, 0]);
d.said = []; d.look(); check("... and then there is silence", d.said.length === 0, d.said);
d.pull(H1).plug("HDMI-A-1 big"); shows("the first one is back: with its settings", d, H1, ["2560x1440@144", 1.25, 1, 1920, 0]);
d.pull(H1).plug("HDMI-A-1 mute"); shows("one that says nothing about itself: the settings stay", d, H1, ["2560x1440@144", 1.25, 1, 1920, 0]);
d.login("DP-1 hd", "HDMI-A-1 small"); check("the login with the other one: it has its own resolution before the shell runs", d.begin[1].width === 1280 && d.begin[1].scale === 1, d.begin[1]);
shows("... and is not turned when the shell is there", d, H1, ["1280x1024@60", 1, 0, 1920, 0]);
d.pull(H1).plug("HDMI-A-1 big"); shows("... the first one is back: with its settings, which the configuration did not use at the login", d, H1, ["2560x1440@144", 1.25, 1, 1920, 0]);
d.login("HDMI-A-1 small"); shows("the login with nothing but the other one", d, H1, ["1280x1024@60", 1, 0, 1920, 0]);
d = new Desk({}); d.saved = { [H1]: S(0, 0, { mode: "1920x1080@240.00", scale: 1.25, what: KINDS.hd.description }) }; d.login(H1 + " hd");
shows("the same screen without the saved refresh rate: the nearest one, the rest stays", d, H1, ["1920x1080@144", 1.25, 0, 0, 0]);
d = new Desk({}); d.saved = { [D1]: S(0, 0), [H1]: S(1920, 0, { mode: "2560x1440@144.00", scale: 1.25 }) }; d.login("DP-1 hd"); d.plug("HDMI-A-1 small");
shows("settings of an older PrivOS do not say for which screen: the resolution tells", d, H1, ["1280x1024@60", 1, 0, 1920, 0]);
d = new Desk({}); d.saved = { [D1]: HD, [H1]: Object.assign({}, BIG, { enabled: false }) };
d.login("DP-1 hd", "HDMI-A-1 big"); shows("switched off in Settings: off", d, H1, ["off"]);
d.pull(H1).plug("HDMI-A-1 small"); shows("... another one is plugged in there: that one is on", d, H1, ["1280x1024@60", 1, 0, 1920, 0]);
d.pull(H1).plug("HDMI-A-1 big"); shows("... the first one is back: off", d, H1, ["off"]);
d.login("DP-1 hd", "HDMI-A-1 small"); shows("... the login with the other one: on", d, H1, ["1280x1024@60", 1, 0, 1920, 0]);
d = new Desk({}); d.saved = { [D1]: HD, [H1]: S(0, 0, { mode: "2560x1440@144.00", mirror: D1, what: KINDS.big.description }) };
d.login("DP-1 hd", "HDMI-A-1 big"); check("the second one shows the picture of the first one", d.list[1].mirrorOf === "0", d.list[1]);
d.pull(H1).plug("HDMI-A-1 small"); check("... another projector does so too, in its own resolution", d.list[1].mirrorOf === "0" && d.list[1].width === 1280, d.list[1]);

// ---- settle(): thousands of random desks. Nobody lies on another, the pointer reaches everybody, whoever stands well stays
let seed = 20261227;
function rnd(n) { seed = (seed * 1103515245 + 12345) % 2147483648; return Math.floor(seed / 65536) % n; }
const SIZES = [[1920, 1080], [2560, 1440], [1280, 1024], [1080, 1920], [3840, 2160], [1536, 864], [1706.6666, 960], [2048, 1152], [5120, 1440]];
function reach(bs) { const seen = [0]; for (let i = 0; i < seen.length; ++i) for (let j = 0; j < bs.length; ++j) if (seen.indexOf(j) < 0 && Places.touch(bs[seen[i]], bs[j])) seen.push(j); return seen.length === bs.length; }
let bad = 0, moved = 0;
for (let i = 0; i < 4000; ++i) {
    const n = 1 + rnd(6), bs = [];
    for (let j = 0; j < n; ++j) { const s = SIZES[rnd(SIZES.length)]; bs.push({ name: "S" + j, x: rnd(9) * 960 - 1920, y: rnd(5) * 540 - 540, w: s[0], h: s[1] }); }
    const to = Places.settle(bs), now = bs.map(b => ({ x: to[b.name][0], y: to[b.name][1], w: b.w, h: b.h }));
    let ok = reach(now) && now[0].x === bs[0].x && now[0].y === bs[0].y;
    for (let a = 0; a < n; ++a) for (let b = a + 1; b < n; ++b) if (Places.overlap(now[a], now[b])) ok = false;
    const again = Places.settle(bs.map((b, k) => Object.assign({}, b, now[k])));                       // a desk without faults stays as it is
    for (let k = 0; k < n; ++k) if (again["S" + k][0] !== now[k].x || again["S" + k][1] !== now[k].y) ok = false;
    if (!ok) { bad += 1; if (bad < 4) console.log("desk " + JSON.stringify(bs) + " -> " + JSON.stringify(to)); }
    if (now.some((b, k) => b.x !== bs[k].x || b.y !== bs[k].y)) moved += 1;
}
check("4000 random desks", bad === 0 && moved > 1000, [bad, moved]);
console.log("RESULT " + count + " " + failed);
"""


def main():
    qml = shutil.which('qml6') or shutil.which('qml')
    if not qml:
        print('SKIPPED: needs qml6 (Qt 6), which runs the JavaScript')
        return 0
    with tempfile.TemporaryDirectory(prefix='privos-places-') as tmp:
        shutil.copy(os.path.join(SHELL, 'places.js'), tmp)
        with open(os.path.join(tmp, 'tests.js'), 'w', encoding='utf-8') as f:
            f.write('.import "places.js" as Places\n' + TESTS)
        with open(os.path.join(tmp, 'run.qml'), 'w') as f:
            f.write('import QtQml\nimport "tests.js" as Tests\nQtObject { Component.onCompleted: { Tests.count; Qt.quit() } }\n')
        env = {'PATH': os.environ.get('PATH', '/usr/bin'), 'HOME': tmp, 'LC_ALL': 'C.UTF-8', 'XDG_RUNTIME_DIR': tmp, 'QT_QPA_PLATFORM': 'offscreen', 'QML_DISABLE_DISK_CACHE': '1',
               'QT_LOGGING_RULES': 'qt.*=false', 'QT_FORCE_STDERR_LOGGING': '1'}
        r = subprocess.run([qml, os.path.join(tmp, 'run.qml')], env=env, capture_output=True, text=True, timeout=120)
    lines = [re.sub(r'^(qml: |js: )', '', l) for l in (r.stdout + r.stderr).splitlines()]
    result = [l for l in lines if l.startswith('RESULT ')]
    for l in lines:
        if not l.startswith('RESULT '):
            print(l[:400])
    if not result:
        print('FAILED: the tests did not run to the end (exit %d)' % r.returncode)
        return 1
    count, failed = map(int, result[0].split()[1:])
    print('placestest: %d checks, %d failed' % (count, failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
