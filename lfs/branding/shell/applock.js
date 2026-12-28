.pragma library
// The rules of the app lock (AppLock.qml) without anything of the desktop, so that tools/logictest.py can check them.

// an id of an app, or "" (it goes into a command of the window manager)
function clean(id) { return typeof id === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/.test(id) ? id : ""; }

// how long to wait after that many wrong tries in a row: five are free, then 30 seconds, doubled every time, at most an hour
function pause(fails) { return fails < 5 ? 0 : Math.min(3600, 30 * Math.pow(2, fails - 5)); }

// 95 -> "1:35"
function clock(seconds) { const s = Math.max(0, Math.ceil(seconds)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); }

// the classes that windows of an app can have: what its entry says, its id, and the last part of a name like com.example.App
function classes(id, startupClass) {
    const out = [id.toLowerCase()];
    const add = c => { if (/^[A-Za-z0-9][A-Za-z0-9 ._-]{0,99}$/.test(c || "") && out.indexOf(c.toLowerCase()) < 0) out.push(c.toLowerCase()); };
    add(startupClass);
    if (id.split(".").length > 2) add(id.split(".").pop());
    return out;
}

// what the window manager is told: ids = the list, open = { id: ... } the ones that are open now, entry(id) -> its startup class
function command(ids, open, entry) {
    const apps = [], names = {};
    for (const raw of ids) {
        const id = clean(raw);
        if (id === "") continue;
        apps.push('["' + id + '"]=' + (id in open ? "false" : "true"));
        for (const c of classes(id, entry(id))) if (!(c in names)) names[c] = id;
    }
    return "privos_applock.set({" + apps.join(",") + "}, {" + Object.keys(names).map(c => '["' + c + '"]="' + names[c] + '"').join(",") + "})";
}

// "windows zen=2 org.x.Y=1" -> { zen: 2, "org.x.Y": 1 }
function counts(text) {
    const out = {};
    for (const w of text.split(" ").slice(1)) {
        const i = w.lastIndexOf("=");
        const n = parseInt(w.substring(i + 1));
        if (i > 0 && n > 0) out[w.substring(0, i)] = n;
    }
    return out;
}

// since when the open apps have no window: only one that had one counts (an app that is still starting has none yet)
function empties(open, before, windows, empty, now) {
    const out = {};
    for (const id in open) if (!windows[id] && (before[id] || empty[id] !== undefined)) out[id] = empty[id] ?? now;
    return out;
}

// which of the open apps have to be locked now. open: { id: when it was used last }, windows: { id: number }, empty: { id: since when it has no window }
function due(open, using, windows, empty, minutes, now) {
    return Object.keys(open).filter(id =>
        (minutes > 0 && id !== using && now - open[id] >= minutes * 60000)          // not used for so long
        || (!windows[id] && empty[id] !== undefined && now - empty[id] >= 30000));  // closed (a program may close a first window and open the real one)
}
