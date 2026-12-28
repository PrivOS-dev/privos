.pragma library
// Where the screens stand: pure functions (tools/placestest.py runs them on the host, tools/screenstest.py the whole thing with virtual monitors).
//
// Every screen has a place on the desk. Hyprland alone does four things with it that nobody wants:
//   * a screen in the middle is unplugged or switched off: a hole stays, and the pointer cannot get to the screen behind it;
//   * a screen without a fixed place goes to sleep and wakes up: it comes back at the right end, so left and right are swapped;
//   * the only screen that is left is one that was switched off in Settings: there is no picture at all, also after a restart;
//   * another screen is plugged in where one with settings was: it gets the resolution of that one forced on it, also when it cannot show it: no picture.
// MonitorKeeper.qml asks plan() what to tell Hyprland. Nothing is said while all is well, so an arrangement made in hyprland.lua stays as it is.

const SLACK = 1.5;              // logical sizes can be fractions (scale 1.25): one pixel more or less is neither a hole nor an overlap

function shared(a, b) {         // how far two boxes overlap in x and in y (negative: the distance between them)
    return [Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x), Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y)];
}
function overlap(a, b) { const s = shared(a, b); return s[0] > SLACK && s[1] > SLACK; }
// the pointer gets from one to the other: they touch along an edge (a common corner is not enough)
function touch(a, b) { const s = shared(a, b); return (Math.abs(s[0]) <= SLACK && s[1] > SLACK) || (Math.abs(s[1]) <= SLACK && s[0] > SLACK); }

// the place nearest to its own where a box touches one of the others and lies on none: [x, y, how far away (0: its own place is fine)]
function nearest(b, others) {
    const free = (x, y) => !others.some(o => overlap({ x: x, y: y, w: b.w, h: b.h }, o));
    if (free(b.x, b.y) && others.some(o => touch(b, o))) return [b.x, b.y, 0];
    const between = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    let best = null;
    for (const o of others) {
        const mx = Math.min(b.w, o.w) / 2, my = Math.min(b.h, o.h) / 2;                  // at least half of the shorter edge is shared
        const x = between(b.x, o.x - b.w + mx, o.x + o.w - mx), y = between(b.y, o.y - b.h + my, o.y + o.h - my);
        for (const c of [[o.x + o.w, y], [o.x - b.w, y], [x, o.y + o.h], [x, o.y - b.h]]) {
            const cx = Math.round(c[0]), cy = Math.round(c[1]);
            const d = (cx - b.x) * (cx - b.x) + (cy - b.y) * (cy - b.y);
            if ((best === null || d < best[2]) && free(cx, cy)) best = [cx, cy, d];      // there always is one: to the right of the rightmost
        }
    }
    return best;
}

// boxes: [{ name, x, y, w, h }], the most important one first (it stays). -> { name: [x, y] }: none lies on another, the pointer reaches all of them, and
// each one stands as near to its own place as that allows
function settle(boxes) {
    const done = [], rest = boxes.slice(), out = {};
    while (rest.length > 0) {
        let at = 0, to = [rest[0].x, rest[0].y];
        if (done.length > 0) {
            let far = Infinity;
            for (let i = 0; i < rest.length && far > 0; ++i) {
                const n = nearest(rest[i], done);
                if (n[2] < far) { at = i; to = [n[0], n[1]]; far = n[2]; }
            }
        }
        const b = rest.splice(at, 1)[0];
        done.push({ x: to[0], y: to[1], w: b.w, h: b.h });
        out[b.name] = to;
    }
    return out;
}

function mirrors(m) { return m.mirrorOf !== undefined && m.mirrorOf !== null && m.mirrorOf !== "none" && m.mirrorOf !== -1; }
function hasPlace(s) { return !!s && typeof s.x === "number" && typeof s.y === "number" && isFinite(s.x) && isFinite(s.y); }
// size in the layout: the mode, turned by the rotation, divided by the scale
function logical(w, h, scale, transform) {
    const odd = (transform % 2) === 1, s = scale > 0 ? scale : 1;
    return [(odd ? h : w) / s, (odd ? w : h) / s];
}

// ---- the settings of a screen hold for the screen that was plugged in there when they were made; what: its maker, model and number
function parts(mode) { const r = /^(\d+)x(\d+)@(\d+(?:\.\d+)?)/.exec(mode || ""); return r ? [parseInt(r[1]), parseInt(r[2]), parseFloat(r[3])] : null; }

// s: what is saved for a connector, m: the screen that is plugged in there now. -> what holds for that screen: s itself, or something that it can show
function own(s, m) {
    const what = (m.description || "").trim(), offers = (m.availableModes || []).map(parts).filter(p => p !== null);
    if (!s || what === "" || offers.length === 0) return s;                                // this screen says nothing about itself: no reason to doubt
    const text = p => p[0] + "x" + p[1] + "@" + p[2].toFixed(2);
    const want = parts(s.mode), other = !!s.what && s.what !== what;
    const same = want === null ? [] : offers.filter(p => p[0] === want[0] && p[1] === want[1]).sort((a, b) => Math.abs(a[2] - want[2]) - Math.abs(b[2] - want[2]));
    if (other || (want !== null && same.length === 0))                                     // its own resolution is the first one that it offers
        return { enabled: other || s.enabled !== false, mode: text(offers[0]), x: s.x, y: s.y, scale: 1, transform: other ? 0 : s.transform || 0, mirror: s.mirror || "" };
    if (want === null || Math.abs(same[0][2] - want[2]) < 1) return s;
    return Object.assign({}, s, { mode: text(same[0]) });                                  // the resolution is there, the refresh rate is not (a weaker cable, for example)
}
// does the screen run with these settings?
function runs(m, s) {
    const want = parts(s.mode);
    return !m.disabled && (want === null || (m.width === want[0] && m.height === want[1] && Math.abs(m.refreshRate - want[2]) < 1))
        && Math.abs(m.scale - (s.scale > 0 ? s.scale : 1)) < 0.01 && (m.transform || 0) === (s.transform || 0);
}

// The same configuration ({ name: { enabled, mode, x, y, scale, transform, mirror } }) with the holes closed: what is shown while Settings holds the desk
function closed(cfg, monitors) {
    const boxes = [];
    for (const name of Object.keys(cfg)) {
        const e = cfg[name];
        if (e.enabled === false || e.mirror || !hasPlace(e)) continue;
        const r = /^(\d+)x(\d+)@/.exec(e.mode || ""), m = monitors.filter(o => o.name === name)[0];
        const size = r ? [parseInt(r[1]), parseInt(r[2])] : m && m.width > 0 ? [m.width, m.height] : null;
        if (!size) return cfg;                                                            // unknown size: leave everything as it is
        const l = logical(size[0], size[1], e.scale, e.transform || 0);
        boxes.push({ name: name, x: e.x, y: e.y, w: l[0], h: l[1] });
    }
    boxes.sort((a, b) => a.x - b.x || a.y - b.y || (a.name < b.name ? -1 : 1));
    const to = settle(boxes), out = {};
    for (const name of Object.keys(cfg)) out[name] = to[name] ? Object.assign({}, cfg[name], { x: to[name][0], y: to[name][1] }) : cfg[name];
    return out;
}

// monitors: what `hyprctl monitors all -j` says. saved: the arrangement from Settings (as above) or null. mem: what this session remembers, { known: { name: [x, y] },
// forced: name, names: "..." }. fresh: Hyprland has just read its configuration again.
// -> { rules: { name: {...} }, mem: {...} }: what to tell Hyprland now ({}: nothing)
function plan(monitors, saved, mem, fresh) {
    const all = saved || {}, desk = {}, known = Object.assign({}, mem.known);
    const real = monitors.filter(m => m.name !== "FALLBACK"), on = real.filter(m => !m.disabled);      // FALLBACK: Hyprland's stand-in while there is no screen
    for (const m of real) if (all[m.name]) desk[m.name] = own(all[m.name], m);
    const names = on.map(m => m.name).sort().join(" ");
    const same = names === mem.names;
    let forced = mem.forced || "";
    const answer = (rules) => ({ rules: rules, mem: { known: known, forced: forced, names: names } });

    // no picture anywhere although a screen is plugged in: switch one on, the computer's own one first
    if (on.length === 0) {
        if (real.length === 0) return answer({});
        const panel = real.filter(m => /^(eDP|LVDS|DSI)/.test(m.name)), m = panel.length > 0 ? panel[0] : real[0];
        forced = m.name;
        return answer({ [m.name]: Object.assign({ mode: "preferred", scale: 1, transform: 0 }, desk[m.name] || {}, { enabled: true, x: 0, y: 0, mirror: "" }) });
    }
    // A screen that is switched off in Settings (or in hyprland.lua: then only the rule above can have switched it on) is on because it was the only one.
    // Now there is another one: off again.
    const off = on.filter(m => desk[m.name] ? desk[m.name].enabled === false : m.name === forced);
    if (off.length > 0 && off.length < on.length) {
        const rules = {};
        for (const m of off) rules[m.name] = { enabled: false };
        forced = "";
        return answer(rules);
    }
    if (!off.some(m => m.name === forced)) forced = "";

    // what a screen has to be told because it does not run with what holds for it (Hyprland still has the rule for the one that was there before); null: all is well
    const wrong = m => desk[m.name] && desk[m.name].enabled !== false && !runs(m, desk[m.name]) ? desk[m.name] : null;
    const rules = {};
    for (const m of on) if (mirrors(m) && wrong(m)) rules[m.name] = Object.assign({}, desk[m.name], { enabled: true });
    // switched off in Settings, but that was another screen
    const wake = real.filter(m => m.disabled && desk[m.name] && desk[m.name].enabled !== false && all[m.name].enabled === false);

    const list = on.filter(m => !mirrors(m)).concat(wake).map(m => {
        const s = desk[m.name], set = wrong(m), mode = set ? parts(set.mode) : null;
        const size = set ? logical(mode ? mode[0] : m.width, mode ? mode[1] : m.height, set.scale, set.transform || 0) : logical(m.width, m.height, m.scale, m.transform || 0);
        const place = hasPlace(s) && s.enabled !== false ? [0, s.x, s.y] : known[m.name] ? [1, known[m.name][0], known[m.name][1]] : [2, m.x, m.y];
        return { name: m.name, rank: place[0], x: place[1], y: place[2], w: size[0], h: size[1], monitor: m, set: set };
    });
    if (list.length < 2 && !list.some(b => b.set)) return answer(rules);                   // one alone cannot stand in a wrong place

    // Hyprland has read its configuration again. Screens without a fixed place then stand in a row, in the order in which they were plugged in: our memory counts.
    // If they do not, somebody has given them a place in hyprland.lua: that counts from now on.
    if (fresh && same) {
        let right = 0, row = true;
        for (const b of list) if (b.rank === 0) right = Math.max(right, b.monitor.x + b.w);
        for (const b of list) {
            if (b.rank === 0) continue;
            if (Math.abs(b.monitor.x - right) > SLACK || Math.abs(b.monitor.y) > SLACK) row = false;
            right = Math.max(right, b.monitor.x + b.w);
        }
        if (!row) for (const b of list) if (b.rank !== 0) { b.x = b.monitor.x; b.y = b.monitor.y; known[b.name] = [b.x, b.y]; }
    }

    list.sort((a, b) => a.rank - b.rank || a.x - b.x || a.y - b.y || (a.name < b.name ? -1 : 1));
    const to = settle(list);
    for (const b of list) {
        const x = Math.round(to[b.name][0]), y = Math.round(to[b.name][1]), m = b.monitor;
        if (!b.set && Math.abs(x - m.x) < 1 && Math.abs(y - m.y) < 1) continue;
        rules[b.name] = b.set || b.rank === 0 ? Object.assign({}, desk[b.name], { enabled: true, x: x, y: y })
            : { enabled: true, mode: m.width + "x" + m.height + "@" + Number(m.refreshRate).toFixed(2), x: x, y: y, scale: Math.round(m.scale * 1000) / 1000, transform: m.transform || 0, mirror: "" };
    }
    // remember where the ones without a saved place stand; while one is missing the others have closed up, and that is not their place
    const complete = Object.keys(known).every(n => list.some(b => b.name === n));
    for (const b of list) if (b.rank !== 0 && (complete || !known[b.name])) known[b.name] = to[b.name];
    return answer(rules);
}
