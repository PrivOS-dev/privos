// What the page on the phone does: takes the key from the address (the part behind # is never sent), encrypts every file piece by piece, and sends it.
const words = {
    en: { title: "Send to your PC", photos: "Choose photos and videos", others: "Choose other files", ready: "Connected with the PC.", busy: "Keep this page open until everything is there.",
          done: "Everything is on the PC. You can close this page.", some: "Not everything arrived.", scan: "Please scan the code on the PC again.",
          lost: "The PC does not answer. Is the window with the code still open there, and is the phone in the same Wi-Fi?", again: "Try again", space: "no room on the PC", unread: "cannot be read",
          wait: "waiting", ok: "on the PC", failed: "did not arrive", foot: "Everything is encrypted on its way. It only goes to the PC that shows the code, inside this Wi-Fi." },
    de: { title: "An deinen PC schicken", photos: "Fotos und Videos auswählen", others: "Andere Dateien auswählen", ready: "Mit dem PC verbunden.", busy: "Lass diese Seite offen, bis alles da ist.",
          done: "Alles ist auf dem PC. Du kannst diese Seite schließen.", some: "Nicht alles ist angekommen.", scan: "Bitte scanne den Code auf dem PC noch einmal.",
          lost: "Der PC antwortet nicht. Ist das Fenster mit dem Code dort noch offen, und ist das Handy im selben WLAN?", again: "Nochmal versuchen", space: "kein Platz auf dem PC", unread: "nicht lesbar",
          wait: "wartet", ok: "auf dem PC", failed: "nicht angekommen", foot: "Alles ist unterwegs verschlüsselt. Es geht nur an den PC, der den Code zeigt, und bleibt in diesem WLAN." }
};
const lang = (navigator.language || "").toLowerCase().startsWith("de") ? "de" : "en", W = words[lang], $ = id => document.getElementById(id);
const PART = 1 << 20, OK = 200, WRONG = 403, FULL = 507, LATER = 503, LOST = 0, UNREAD = -1;
const kind = (/iPhone|iPad|Android/.exec(navigator.userAgent) || [navigator.maxTouchPoints > 1 && /Mac/.test(navigator.platform || "") ? "iPad" : ""])[0];

document.documentElement.lang = lang;
for (const [id, text] of [["title", W.title], ["l1", W.photos], ["l2", W.others], ["again", W.again], ["foot", W.foot]]) $(id).textContent = text;
// (an iPhone turns its HEIC pictures into JPEG when the page asks for the usual kinds; most programs cannot open HEIC)
$("photos").accept = kind.startsWith("iP") ? "image/jpeg,image/png,image/gif,video/*" : "image/*,video/*";

// the key stays in this tab only: not in the address, so not in the history of the browser either
let key = null;
{
    let k = location.hash.slice(1);
    try { if (k) sessionStorage.setItem("key", k); else k = sessionStorage.getItem("key") || ""; } catch (e) {}
    if (location.hash) history.replaceState(null, "", location.pathname);
    if (/^[\w-]{43}$/.test(k)) key = Uint8Array.from(atob(k.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
}

function state(text, tone) { $("state").textContent = text; $("state").className = tone || ""; }
const sleep = ms => new Promise(r => setTimeout(r, ms));

const text = o => new TextEncoder().encode(JSON.stringify(o));
const fresh = () => crypto.getRandomValues(new Uint8Array(8));

// every piece: 8 bytes that belong to the file, its number, and the encrypted bytes
function pack(id, number, data) {
    const nonce = new Uint8Array(12);
    nonce.set(id);
    new DataView(nonce.buffer).setUint32(8, number, true);
    const sealed = seal(key, nonce, data), body = new Uint8Array(12 + sealed.length);
    body.set(nonce);
    body.set(sealed, 12);
    return body;
}
// -> what the PC answers, LOST (0) when there is no answer: nothing went on for `patience` milliseconds
function once(body, patience) {
    return new Promise(done => {
        const x = new XMLHttpRequest();
        let t = 0;
        const more = () => { clearTimeout(t); t = setTimeout(() => x.abort(), patience); };
        x.open("POST", location.pathname);
        x.upload.onprogress = more;
        x.onloadend = () => { clearTimeout(t); done(x.status); };
        more();
        x.send(body);
    });
}
async function alive(tries) {
    for (let i = 0; i < tries; ++i) {
        const s = await once(pack(fresh(), 0, text({ hello: kind })), 5000);
        if (s !== LOST) return s;
        await sleep(500 << i);
    }
    return LOST;
}
async function post(id, number, data) {
    const body = pack(id, number, data);
    for (let tries = 0; ; ) {
        const s = await once(body, 20000);
        if (s === LATER) { await sleep(800); continue; }
        if (s !== LOST || ++tries > 5) return s;
        const a = await alive(3);                   // (is the PC there at all? The phone may have slept, or the Wi-Fi was away for a moment)
        if (a !== OK) return a;
    }
}

const items = [];
let running = false;

function add(files) {
    for (const f of files) {
        const li = document.createElement("li"), row = document.createElement("div"), name = document.createElement("span"), note = document.createElement("span"), bar = document.createElement("progress");
        name.textContent = f.name;
        note.textContent = W.wait;
        bar.max = 1;
        bar.value = 0;
        row.append(name, note);
        li.append(row, bar);
        $("list").append(li);
        items.push({ file: f, li, note, bar, state: "wait" });
    }
    run();
}

async function send(item) {
    const f = item.file, id = fresh();
    let s = await post(id, 0, text({ name: f.name, size: f.size, time: f.lastModified }));
    for (let at = 0, n = 1; s === OK && at < f.size; at += PART, ++n) {
        let data;
        try { data = new Uint8Array(await new Response(f.slice(at, at + PART)).arrayBuffer()); } catch (e) { return UNREAD; }
        if (data.length !== Math.min(PART, f.size - at)) return UNREAD;
        s = await post(id, n, data);
        item.bar.value = Math.min(1, (at + data.length) / f.size);
        item.note.textContent = Math.floor(item.bar.value * 100) + " %";
    }
    return s;
}

async function run() {
    if (running || !key) return;
    running = true;
    $("again").hidden = true;
    state(W.busy);
    let s = OK;
    for (let item; (item = items.find(i => i.state === "wait")); ) {
        item.li.scrollIntoView({ block: "nearest" });
        s = await send(item);
        if (s === LOST || s === WRONG) break;
        item.state = s === OK ? "ok" : "bad";
        item.li.className = s === OK ? "done" : "bad";
        item.note.textContent = s === OK ? W.ok : s === FULL ? W.space : s === UNREAD ? W.unread : W.failed;
        item.bar.hidden = true;
        item.file = null;
    }
    running = false;
    if (s === WRONG) { key = null; $("choose").hidden = true; state(W.scan, "bad"); }
    else if (s === LOST) { state(W.lost, "bad"); $("again").hidden = false; }
    else if (items.some(i => i.state === "bad")) state(W.some, "bad");
    else state(W.done, "good");
}

async function hello() {
    $("again").hidden = true;
    const s = key ? await alive(3) : WRONG;
    $("choose").hidden = s === WRONG;
    if (s === OK) state(W.ready, "good");
    else if (s === WRONG) state(W.scan, "bad");
    else { state(W.lost, "bad"); $("again").hidden = false; }
}

for (const id of ["photos", "others"]) $(id).addEventListener("change", e => { add(Array.from(e.target.files)); e.target.value = ""; });
$("again").addEventListener("click", () => items.some(i => i.state === "wait") ? run() : hello());
window.addEventListener("beforeunload", e => { if (running) e.preventDefault(); });
hello();
