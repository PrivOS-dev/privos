.pragma library
// What the pages of the vault and the card that types a login work out (Vault.qml, VaultCards.qml), without anything of the desktop: tools/logictest.py checks it.

// ---------------------------------------------------------------- logins
// "https://www.example.org:8443/login" -> "example.org"; "" when that is no address of a website
function host(url) {
    const m = /^(?:[a-z][a-z0-9+.-]*:\/\/)?(?:[^\/?#@\s]*@)?([^\/?#:@\s]+)(?::\d+)?(?:[\/?#]|$)/i.exec((url || "").trim());
    return m && m[1].indexOf(".") > 0 ? m[1].toLowerCase().replace(/^www\./, "") : "";
}
// the address as a browser takes it, or "": nothing but websites is ever opened
function web(url) {
    const u = (url || "").trim();
    if (/^https?:\/\/[^\s\/]+/i.test(u)) return u;
    return host(u) !== "" && !/^[a-z][a-z0-9+.-]*:(?!\d)/i.test(u) ? "https://" + u : "";
}
// the name in the middle: accounts.google.co.uk -> google
function site(h) {
    const p = h.split(".");
    return p.length < 2 ? "" : p[p.length - (p.length > 2 && p[p.length - 2].length <= 3 ? 3 : 2)];
}
// is this word (or these words) in the text, and not as a part of another word?
function says(text, word) {
    const t = (text || "").toLowerCase(), w = (word || "").toLowerCase();
    const part = c => c !== "" && (c.toLowerCase() !== c.toUpperCase() || (c >= "0" && c <= "9"));
    if (w.length < 2) return false;
    for (let i = t.indexOf(w); i >= 0; i = t.indexOf(w, i + 1)) if (!part(t.charAt(i - 1)) && !part(t.charAt(i + w.length))) return true;
    return false;
}
function sorted(list) { return list.slice().sort((a, b) => a.title.localeCompare(b.title) || a.user.localeCompare(b.user)); }
// every word that was typed has to be somewhere in it
function find(list, query, fields) {
    const words = (query || "").toLowerCase().split(/\s+/).filter(w => w !== "");
    return words.length === 0 ? list : list.filter(l => { const t = fields.map(f => l[f] || "").join("\n").toLowerCase(); return words.every(w => t.indexOf(w) >= 0); });
}

// ---- which login fits the window { class, title }
const TERMINALS = ["kitty", "foot", "footclient", "alacritty", "xterm"];
const BROWSERS = ["zen", "firefox", "librewolf", "torbrowser", "tor browser", "mullvadbrowser", "chromium", "chrome", "brave", "vivaldi"];
function isTerminal(win) { return win !== null && TERMINALS.indexOf(win.class.toLowerCase()) >= 0; }
function isBrowser(win) { return win !== null && BROWSERS.some(b => says(win.class.replace(/_/g, " "), b)); }
function key(win) { return win === null ? "" : isBrowser(win) ? win.class + "\n" + win.title : win.class; }
function fits(l, win, used) {
    if (win === null) return 0;
    const h = host(l.url);
    if (used[key(win)] === l.id) return 100;
    if (h !== "" && says(win.title, h)) return 80;
    if (says(win.title, l.title)) return 60;
    if (site(h).length > 2 && says(win.title, site(h))) return 50;
    const app = win.class.replace(/_/g, " ");
    return !isBrowser(win) && !isTerminal(win) && (says(app, l.title) || (site(h).length > 2 && says(app, site(h)))) ? 40 : 0;
}
// for the card: first what fits the window, then what was used last (recent: ids), then by name. `best`: it fits
function rank(logins, win, query, used, recent) {
    const late = id => { const i = recent.indexOf(id); return i < 0 ? recent.length : i; };
    return find(logins, query, ["title", "user", "url"]).map(l => Object.assign({}, l, { best: fits(l, win, used) }))
        .sort((a, b) => b.best - a.best || late(a.id) - late(b.id) || a.title.localeCompare(b.title) || a.user.localeCompare(b.user));
}
// what can be typed of a login: in the order of the Tab key
function kinds(l) {
    if (!l) return [];
    return [l.user !== "" && l.has ? "both" : "", l.user !== "" ? "user" : "", l.has ? "password" : "", l.code ? "code" : ""].filter(k => k !== "");
}

// ---------------------------------------------------------------- 2FA codes
function spaced(code) { const n = Math.floor(code.length / 2); return code.substring(0, n) + " " + code.substring(n); }

// ---------------------------------------------------------------- notes
// goes through the lines of a note that are no program text: line(text, box): box = the number of its box ("- [ ] milk"), or -1
function walk(text, line) {
    let fence = "", box = -1;
    return text.split("\n").map(l => {
        const f = /^\s*(```|~~~)/.exec(l);
        if (f && (fence === "" || f[1] === fence)) { fence = fence === "" ? f[1] : ""; return l; }
        if (fence !== "") return l;
        const m = /^(\s*(?:[-*+]|\d+[.)])\s+)\[([ xX])\](\s.*|)$/.exec(l);
        if (m) box += 1;
        return line(l, m ? box : -1, m);
    }).join("\n");
}
// the note as Markdown for reading. Links between notes and boxes can be clicked. A picture from the internet and HTML stay plain text: reading a note
// must not contact anybody (an invisible sign after "!" and "<" does that; it looks the same)
function reading(text) {
    const plain = s => s.replace(/([\\`*_~])/g, "\\$1");
    const links = s => s.replace(/\[\[([^\[\]|#^]+)([#^][^\[\]|]*)?(?:\|([^\[\]]+))?\]\]/g, (all, name, part, shown) =>
        "[" + plain((shown || name).trim()) + "](note:" + encodeURIComponent(name.trim()).replace(/\(/g, "%28").replace(/\)/g, "%29") + ")");
    const safe = text.replace(/<(?=[a-z\/!?])/gi, "<⁠").replace(/!(?=\[)/g, "!⁠");
    return walk(safe, (l, box, m) => {
        const parts = (box < 0 ? l : m[3]).split(/(`[^`]*`)/).map((s, i) => i % 2 ? s : links(s)).join("");
        return box < 0 ? parts : m[1] + "[" + (m[2] === " " ? "☐" : "☑") + "](box:" + box + ")" + parts;
    });
}
// Qt reads the Markdown and writes it down as HTML (VaultNotes.qml); this changes only how that looks: the colour of a link cannot be set otherwise.
// c: { link, box, code, line, quiet, paper (the background) }
function dress(html, c) {
    return html.replace(/<img\b[^>]*>/gi, "").replace(/<body\b[^>]*>/i, "<body>")
        .replace(/(<a href="([^"]*)"><span style=")([^"]*)"/g, (all, start, to, style) =>
            start + style.replace(/\s*(text-decoration|color):[^;]*;/g, "") + (to.startsWith("box:") ? " text-decoration: none; color:" + c.box : " text-decoration: underline; color:" + c.link) + ';"')
        .replace(/(<li\b[^>]*>)(?=<a href="box:)/g, '$1<span style=" color:' + c.paper + ';">\u2060</span>')     // (Qt paints the dot of a list like the first sign of the line: next to a box nobody should see it)
        .replace(/<h[1-6] style="[^"]*"/g, all => all.replace(/margin-top:0px; margin-bottom:0px;/, "margin-top:14px; margin-bottom:6px;"))
        .replace(/font-size:xx-large;/g, "font-size:21px;").replace(/font-size:x-large;/g, "font-size:17px;").replace(/font-size:large;/g, "font-size:15px;")
        .replace(/font-family:'[Mm]onospace';/g, "background-color:" + c.code + ";")
        .replace(/(<p style=")([^"]*margin-left:[4-9]0px;)/g, "$1 color:" + c.quiet + ";$2")
        .replace(/<table border="1" style="/g, '<table border="1" style=" border-color:' + c.line + ";");
}
// the n-th box, the other way round
function toggle(text, n) { return walk(text, (l, box, m) => box === n ? m[1] + "[" + (m[2] === " " ? "x" : " ") + "]" + m[3] : l); }
// the note that a link means: "Plan" or "Work/Plan"; null when there is none yet
function target(notes, name) {
    const n = name.toLowerCase(), full = x => (x.folder === "" ? "" : x.folder + "/") + x.name;
    return notes.find(x => full(x).toLowerCase() === n) || notes.find(x => x.name.toLowerCase() === n.split("/").pop()) || null;
}
function daily(date) { const two = n => String(n).padStart(2, "0"); return "Daily/" + date.getFullYear() + "-" + two(date.getMonth() + 1) + "-" + two(date.getDate()); }
