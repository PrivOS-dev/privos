.pragma library
// What the music part of the bar shows: pure functions (tools/logictest.py runs them on the host).

// Titles come from web pages and from programs: one line, without control characters and without the marks that turn the direction of the text
// (they could make the bar read differently from what it is)
function clean(s) {
    return String(s ?? "").replace(/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]/g, " ").replace(/\s+/g, " ").trim();
}
function line(title, artist) {
    const t = clean(title), a = clean(artist);
    return t === "" ? a : a === "" || t.toLowerCase().indexOf(a.toLowerCase()) >= 0 ? t : a + " – " + t;
}

// which player the bar and the keys mean: one that plays (the one that played last, if several do), otherwise the one that played last, otherwise
// the first that has something loaded. players: [{ name, playing, stopped, line }, ...]; last: its name. -> index, or -1
function pick(players, last) {
    const find = f => players.findIndex(f);
    let i = find(p => p.playing && p.name === last);
    if (i < 0) i = find(p => p.playing);
    if (i < 0) i = find(p => p.name === last && !p.stopped && p.line !== "");
    if (i < 0) i = find(p => !p.stopped && p.line !== "");
    return i;
}

// 75.4 -> "1:15", 3675 -> "1:01:15"
function time(seconds) {
    const s = Math.max(0, Math.floor(Number(seconds) || 0)), two = n => (n < 10 ? "0" : "") + n;
    const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60);
    return h > 0 ? h + ":" + two(m) + ":" + two(s % 60) : m + ":" + two(s % 60);
}
