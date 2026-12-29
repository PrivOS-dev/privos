.pragma library

// What an app asks (Portal.qml): the words of the portal -> what the windows show, and back

function text(s) { return typeof s === "string" ? s : ""; }
// the button texts of a program have an underscore before the letter for the keyboard
function label(s) { return text(s).replace(/_(.)/g, "$1").replace(/[\u0000-\u001f]/g, " ").trim().substring(0, 40); }
// [[id, its text, [[value, text], ...], what it takes by itself], ...]
function choices(a) {
    return (Array.isArray(a) ? a : []).filter(c => Array.isArray(c) && c.length === 4 && Array.isArray(c[2]))
        .map(c => [text(c[0]), text(c[1]).substring(0, 200), c[2].map(o => [text(o[0]), text(o[1]).substring(0, 80)]), text(c[3])]);
}

// an app wants to see a screen or a window ("cast"), or it does so now ("casting"): from xdg-desktop-portal-hyprland
function cast(o) {
    if (o.kind === "casting") return { kind: "casting", app: text(o.app), what: o.what === "window" ? "window" : "screen", name: text(o.name).substring(0, 200) };
    const types = typeof o.types === "number" ? o.types : 1;               // 1: screens, 2: windows
    return { kind: "cast", app: text(o.app), choices: [],
             screens: (types & 1) && Array.isArray(o.screens) ? o.screens.map(text).filter(n => n !== "") : [],
             windows: (types & 2) && Array.isArray(o.windows) ? o.windows.filter(w => w !== null && typeof w === "object" && /^\d+$/.test(w.id))
                 .map(w => ({ id: w.id, address: text(w.address), app: text(w["class"]).substring(0, 100), title: text(w.title).substring(0, 200) })) : [] };
}

// a line of the socket -> the question, or null
function read(line) {
    let o;
    try { o = JSON.parse(line); } catch (e) { return null; }
    if (o === null || typeof o !== "object" || !["open", "save", "files", "app", "access", "cast", "casting"].includes(o.kind)) return null;
    if (o.kind.startsWith("cast")) return cast(o);
    const q = { kind: o.kind, app: text(o.app), title: text(o.title).substring(0, 300), choices: choices(o.choices), label: label(o.accept_label) };
    if (o.kind === "app") {
        q.apps = (Array.isArray(o.apps) ? o.apps : []).map(a => text(a).replace(/\.desktop$/, "")).filter(a => a !== "");
        q.last = text(o.last_choice).replace(/\.desktop$/, "");
        q.what = (text(o.filename) || text(o.uri) || text(o.content_type)).substring(0, 400);
    } else if (o.kind === "access") {
        q.subtitle = text(o.subtitle).substring(0, 300);
        q.body = text(o.body).substring(0, 1500);
        q.yes = label(o.grant_label);
        q.no = label(o.deny_label);
    } else {
        q.many = o.multiple === true;
        q.directory = o.directory === true;
        q.filters = (Array.isArray(o.filters) ? o.filters : []).filter(f => Array.isArray(f) && Array.isArray(f[1])).map(f => ({ name: text(f[0]), rules: f[1].filter(r => Array.isArray(r) && typeof r[1] === "string") }));
        q.current = JSON.stringify(o.current_filter ?? null);
        q.name = text(o.current_name);
        q.folder = text(o.current_folder);
        q.file = text(o.current_file);
        q.names = (Array.isArray(o.files) ? o.files : []).map(text).filter(n => n !== "");
    }
    return q;
}

function base(p) { return p.substring(p.lastIndexOf("/") + 1); }

// the question -> what FilesStore wants to know. entry: the launcher entry of the app, last: the folder it had last, tr: the translation
function pick(q, entry, last, tr) {
    const filters = q.filters.map(f => ({ name: f.name !== "" ? f.name : f.rules.map(r => r[1]).join(", "), rules: f.rules }));
    const mode = q.kind === "open" ? (q.directory ? "folder" : "open") : q.kind;
    let at = q.filters.findIndex(f => JSON.stringify([f.name, f.rules]) === q.current);
    const all = filters.length === 0 || filters.some(f => f.rules.some(r => r[0] === 0 && (r[1] === "*" || r[1] === "*.*")));
    if (!all) filters.push({ name: tr("All files"), rules: [[0, "*"]] });               // the last word is the user's
    const chosen = {};
    for (const c of q.choices) chosen[c[0]] = c[3] !== "" ? c[3] : c[2].length > 0 ? c[2][0][0] : "false";
    return { mode: mode, many: q.many, app: entry?.name ?? q.app, icon: entry?.icon ?? "", boxed: q.app !== "", title: q.title, label: q.label, names: q.names, name: q.file !== "" ? base(q.file) : q.name,
             start: q.file !== "" ? q.file.substring(0, q.file.lastIndexOf("/")) || "/" : q.folder !== "" ? q.folder : last,
             filters: mode === "folder" || mode === "files" ? [] : filters, filter: Math.max(0, at), given: q.filters.length, choices: q.choices, chosen: chosen };
}

function answer(p, paths, filter, chosen) {
    return { response: 0, paths: paths, filter: filter < p.given ? filter : -1, choices: Object.entries(chosen) };
}
