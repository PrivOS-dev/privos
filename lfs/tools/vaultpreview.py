"""The pages "Passwords", "2FA codes" and "Notes" of the vault, and the two cards that use it without the Files window, for shellpreview.py: made-up data,
what a scenario shows, and a scripted run (vault-flow) that presses the keys and buttons of all of them against the real helper. The keys below are made up, too."""
import json
import os

LOGINS = [
    ('Example Mail', 'violet@example.org', 'correct horse battery staple', 'https://mail.example.org/login', ''),
    ('Example Hub', 'violet', 'k7#Tq-vR2m!xWz9p', 'https://www.examplehub.org', 'The recovery codes are in the folder Papers.'),
    ('Forum', 'violet42', 'sunflower', 'https://forum.example.net', ''),
    ('Library', '0042 1337', 'sunflower', 'library.example', ''),
    ('Router at home', 'admin', 'w3Lc0me!To-the.router', 'http://192.168.0.1', ''),
    ('Shop', 'violet@example.org', 'h4#jKp2-LmNq', 'https://shop.example.com', ''),
]
CODES = [('Example Hub', 'violet', 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'), ('Example Mail', 'violet@example.org', 'KRSXG5CTMVRXEZLUKRSXG5CTMVRXEZLU'), ('Shop', 'violet@example.org', 'MZXW6YTBOJRGC6TTMZXW6YTBOJRGC6TT')]
PLAN = """# Moving in May

The keys are with [[Mr Example]]. The plan of the flat is in *Papers*.

- [x] cancel the old contract
- [ ] measure the kitchen
- [ ] ask for the **van**
    - [ ] who drives?

1. boxes from the cellar
2. lamps

> Call before noon.

`sudo` is not needed here. More: https://example.org/moving

| What | Who |
|------|-----|
| sofa | Kim |
| plants | me |
"""
NOTES = [('Mr Example', 'Phone 0123 456789, best in the morning.\nSee [[Moving]].'), ('Books', '# Books\n\nto read, some day'), ('Daily/2026-12-24', 'Snow! Walked to the lake.'), ('Moving', PLAN)]


def fill(h):
    ids = {}
    for title, user, password, url, note in LOGINS:
        ids[title] = h.call('login_save', login={'title': title, 'user': user, 'password': 'an earlier one' if title == 'Example Hub' else password, 'url': url, 'note': note})['id']
    title, user, password, url, note = LOGINS[1]
    h.call('login_save', login={'id': ids[title], 'title': title, 'user': user, 'password': password, 'url': url, 'note': note})
    for issuer, name, key in CODES:
        h.call('code_add', issuer=issuer, name=name, text=key)
    for name, text in NOTES:
        h.call('note_save', path=h.call('note_new', name=name)['path'], text=text)


def is_page(sc):
    return sc.startswith(('files-logins', 'files-codes', 'files-notes')) or sc == 'vault-flow'


def wants(sc):
    """is this one of ours, and does its vault have something in it?"""
    return (is_page(sc) or sc.startswith('vault')) and not sc.endswith('-none') and sc != 'vault-flow'


def patches(sc):
    """{ file: [(old, new)] } for the pages: what is chosen or open on the picture"""
    late = lambda what: '    Timer { interval: 2200; running: true; onTriggered: { %s } }\n' % what
    do = {'files-logins': ('VaultLogins', 'pg.chosen = Vault.logins.find(l => l.title === "Example Hub").id;'),
          'files-logins-edit': ('VaultLogins', 'pg.chosen = Vault.logins.find(l => l.title === "Forum").id; pg.begin("edit");'),
          'files-logins-delete': ('VaultLogins', 'pg.chosen = Vault.logins.find(l => l.title === "Forum").id; gone.open();'),
          'files-codes': ('VaultCodes', 'pg.chosen = Vault.codes[1].id;'),
          'files-codes-qr': ('VaultCodes', 'pg.chosen = Vault.codes[0].id; pg.draw();'),
          'files-codes-add': ('VaultCodes', 'add.ask();'),
          'files-notes': ('VaultNotes', 'pg.show("/Notes/Moving.md");'),
          'files-notes-write': ('VaultNotes', 'pg.show("/Notes/Moving.md", true);')}.get(sc)
    out = {}
    if do:
        out[do[0] + '.qml'] = [('    signal rest()', late(do[1]) + '    signal rest()')]
    if sc == 'files-logins-edit':
        out['VaultLoginEdit.qml'] = [('            e.ready = true;\n', '            e.ready = true;\n            e.dice = true; e.roll();\n')]
    return out


WINDOW = {'vault-type': ('zen', 'Sign in to Example Hub - Zen Browser'), 'vault-type-locked': ('zen', 'Sign in to Example Hub - Zen Browser'), 'vault-type-none': ('zen', 'Sign in to Example Hub - Zen Browser'),
          'vault-type-search': ('discord', 'Discord'), 'vault-type-copy': None}
FOUND = {'vault-qr': [{'kind': 'code', 'issuer': 'Example Hub', 'name': 'violet', 'count': 1, 'scan': 0}], 'vault-qr-saved': [{'kind': 'code', 'issuer': 'Example Hub', 'name': 'violet', 'count': 1, 'scan': 0}],
         'vault-qr-ask': [{'kind': 'code', 'issuer': 'Example Hub', 'name': 'violet', 'count': 1, 'scan': 0}],
         'vault-qr-empty': [], 'vault-qr-many': [{'kind': 'link', 'text': 'https://example.org/a/very/long/path/that/goes/on?and=on&and=on'}, {'kind': 'wifi', 'name': 'Example Cafe', 'password': 'espresso1', 'hidden': False}, {'kind': 'bad', 'why': 'codekind'}]}


def content(sc, password):
    if sc == 'vault-flow':
        return '        VaultFlow { anchors.fill: parent }\n', {}
    asks = sc in ('vault-type-locked', 'vault-type-none', 'vault-qr-ask')
    opened = '' if asks else 'if (ok) Vault.store.unlock("%s", false); ' % password
    if sc.startswith('vault-type'):
        w = WINDOW[sc]
        search = 'Timer { interval: 2500; running: %s; onTriggered: { box.text = "sh"; } }' % ('true' if sc == 'vault-type-search' else 'false')
        return '''        Item {
            id: fake
            property var win: %s
            property string note: %s
            function closeType() {}
            function go() {}
            Component.onCompleted: Vault.store.enter((ok, d) => { %s})
        }
        Rectangle { anchors.fill: parent; color: "black"; opacity: 0.4 }
        TypeCard { anchors.horizontalCenter: parent.horizontalCenter; y: Math.max(Theme.bar + 90, parent.height * 0.24); cards: fake }
''' % (json.dumps({'address': '0x1', 'class': w[0], 'title': w[1]} if w else None), json.dumps('Another window is in front now. Nothing was typed.' if sc == 'vault-type-search' else ''), opened), {
            'TypeCard.qml': [('    MouseArea { anchors.fill: parent }              // clicks on the card do not close it\n', '    MouseArea { anchors.fill: parent }\n    ' + search + '\n')]}
    more = {'vault-qr-saved': 'if (Vault.codes.length === 0) { Vault.read("codes"); return; } card.saved = { 0: [Vault.codes[0].id] }; card.tell(true, I18n.tr("Saved in the vault."));', 'vault-qr-ask': 'card.save(card.found[0]);'}.get(sc, '')
    return '''        Item {
            id: fake
            property var found: %s
            property string trouble: ""
            function closeQr() {}
            function again() {}
            Component.onCompleted: Vault.store.enter((ok, d) => { %s})
        }
        Rectangle { anchors.fill: parent; color: "black"; opacity: 0.6 }
        QrCard { anchors.centerIn: parent; cards: fake }
''' % (json.dumps(FOUND[sc]), opened), {
        'QrCard.qml': [('    MouseArea { anchors.fill: parent }              // clicks on the card do not close it\n', '    MouseArea { anchors.fill: parent }\n    Timer { interval: 900; repeat: %s; running: true; onTriggered: { %s } }\n' % ('true' if sc == 'vault-qr-saved' else 'false', more))]}


# ---------------------------------------------------------------- the scripted run
# What the helper starts, as scripts that write down what they got (nothing of the real desktop is touched)
TOOLS = {
    'wl-copy': '#!/bin/sh\nprintf "%s\\n" "$*" > "@REC@/copy.args"\nexec cat > "@REC@/copy"\n',
    'timeout': '#!/bin/sh\nshift\nprintf "timeout " > "@REC@/copy.how"\nexec "$@"\n',
    'grim': '#!/bin/sh\nprintf "P6\\n1 1\\n255\\n000"\n',
    'privos-qr': '#!/bin/sh\ncat > /dev/null\nexec cat "@REC@/qr"\n',
    'privos-type': '#!/bin/sh\nexec cat > "@REC@/type"\n',
    'xdg-open': '#!/bin/sh\nprintf "%s" "$1" > "@REC@/open"\n',
}
CSV = 'name,url,username,password,note\n"Old, mail",https://old.example.org/login,violet,"pass,with ""quotes""","two\nlines"\nExample Hub,https://www.examplehub.org,violet,hunter2,\n,,,,\n'


def tools(root):
    """-> the folder where the scripts write"""
    rec = os.path.join(root, 'home', 'rec')
    os.makedirs(rec, exist_ok=True)
    for name, text in TOOLS.items():
        p = os.path.join(root, 'bin', name)
        open(p, 'w').write(text.replace('@REC@', rec))
        os.chmod(p, 0o755)
    open(os.path.join(rec, 'qr'), 'w').write(''.join(json.dumps({'text': t}) + '\n' for t in ('otpauth://totp/Example%20Hub:violet?secret=JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP&issuer=Example%20Hub', 'https://example.org/x')))
    open(os.path.join(root, 'home', 'Downloads', 'logins.csv'), 'w', newline='').write(CSV)
    return rec


# a list of steps { name, run, until, check }: run once, wait until, check says true or what is wrong
RUNNER = r'''import QtQuick
import Quickshell
Item {
    id: runner
    property var steps: []
    property var say: () => ""
    property int at: 0
    property int waited: 0
    property int failed: 0
    property bool started: false
    Timer {
        id: clock
        interval: 40; repeat: true; running: true
        onTriggered: {
            if (runner.at >= runner.steps.length) return;
            const st = runner.steps[runner.at];
            if (!runner.started) {
                runner.started = true;
                runner.waited = 0;
                try { if (st.run) st.run(); } catch (e) { console.log("FLOW-FAIL " + st.name + " (run) " + e); runner.failed++; }
                return;
            }
            let ok = false;
            try { ok = st.until ? st.until() : true; } catch (e) { ok = false; }
            runner.waited += clock.interval;
            if (!ok && runner.waited < (st.patience ?? 6000)) return;
            let r = true;
            try { if (ok && st.check) r = st.check(); } catch (e) { r = String(e); }
            const good = ok && r === true;
            if (!good) runner.failed++;
            console.log((good ? "FLOW-OK " : "FLOW-FAIL ") + st.name + (good ? "" : "  -- " + (ok ? r : "timed out: " + runner.say())));
            runner.at++;
            runner.started = false;
            if (runner.at >= runner.steps.length) { console.log("FLOW-DONE failed=" + runner.failed); Qt.quit(); }
        }
    }
}
'''

FLOW = r'''import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "vault.js" as V
Item {
    id: root
    readonly property var s: Vault.store
    readonly property string rec: "@REC@"
    readonly property string home: "@HOME@"
    property string card: ""
    property var said: null                    // what a card wants to do
    property var asked: null
    property string record: ""
    property var win: ({ address: "0x1", class: "zen", title: "Sign in to Example Hub - Zen Browser" })

    Rectangle { anchors.fill: parent; color: Theme.bg }
    Loader { id: page; anchors.fill: parent; active: root.card === ""; sourceComponent: FilesView { store: Vault.store } }
    Item {
        id: fake
        property var win: root.win
        property string note: ""
        property var found: []
        property string trouble: ""
        function closeType() { root.said = "closed"; }
        function go(l, what, enter) { root.said = [l.title, what, enter]; }
        function closeQr() { root.said = "closed"; }
        function again() { root.said = "again"; }
    }
    Loader { anchors.centerIn: parent; active: root.card === "type"; sourceComponent: TypeCard { cards: fake } }
    Loader { anchors.centerIn: parent; active: root.card === "qr"; sourceComponent: QrCard { cards: fake } }
    Connections { target: Vault; function onChoose(question, done) { root.said = JSON.parse(question).kind; done(root.home + "/Downloads/logins.csv"); } }
    Process { id: reader; property string file: ""; command: ["cat", reader.file]; stdout: StdioCollector { onStreamFinished: root.record = text } }
    function look(name) { record = ""; reader.file = rec + "/" + name; reader.running = true; }
    function there(what) { if (record !== what && !reader.running) reader.running = true; return record === what; }

    TestEvent { id: ev }
    function key(k, mods) { ev.keyClick(k, mods ?? Qt.NoModifier, -1); }
    function write(text) { for (const c of text) ev.keyClickChar(c, Qt.NoModifier, -1); }
    function ask(cmd, params) { asked = null; s.request(cmd, params, (ok, d) => { root.asked = { ok: ok, d: d }; }); }
    // everything that is seen
    function seen(it, f) {
        if (!it || !it.visible || it.opacity === 0) return null;
        for (let i = it.children.length - 1; i >= 0; --i) { const r = seen(it.children[i], f); if (r) return r; }       // (what lies on top comes first)
        return f(it) ? it : null;
    }
    function named(what) { return seen(root, i => (i.label === what || (i.text === what && i.label === undefined)) && i.enabled); }
    function field() { return seen(root, i => i.echoMode !== undefined && i.activeFocus); }         // a text field that has the keyboard
    function icon(what) { return seen(root, i => i.icon === what && i.enabled); }
    function click(i, twice) {
        if (!i) { console.log("FLOW-NOTE nothing to click"); return; }
        if (twice) ev.mouseDoubleClickSequence(i, i.width / 2, i.height / 2, Qt.LeftButton, Qt.NoModifier, -1);
        else ev.mouseClick(i, i.width / 2, i.height / 2, Qt.LeftButton, Qt.NoModifier, -1);
    }
    function is(a, b) { return JSON.stringify(a) === JSON.stringify(b) || JSON.stringify(a) + " is not " + JSON.stringify(b); }
    readonly property var pg: seen(root, i => i.press !== undefined && i.rows !== undefined && i.chosen !== undefined || i.toggle === undefined && i.follow !== undefined && i.dirty !== undefined)

    FlowRunner {
        id: runner
        say: () => JSON.stringify({ vault: root.s.vaultState, page: root.s.page, path: root.s.path, notice: root.s.notice, error: root.s.lockError, logins: Vault.logins.length, codes: Vault.codes.length, notes: Vault.notes.map(n => n.path), said: root.said, asked: root.asked, record: root.record })
        steps: [
            // ---- passwords
            { name: "the page of a locked vault asks for the password", until: () => s.lockPage && s.vaultState === "locked" && s.page === "logins" && field() },
            { name: "... typed: the page is there, without logins", run: () => { write("@PASSWORD@"); key(Qt.Key_Return); }, until: () => Vault.open && Vault.have.logins === true && named("New login"), check: () => is(Vault.logins.length, 0) },
            { name: "a new login: the first field has the keyboard", run: () => click(named("New login")), until: () => named("What it is for") },
            { name: "... the keys fill the fields, Tab goes on, Enter saves", run: () => { write("Example Hub"); key(Qt.Key_Tab); write("violet"); key(Qt.Key_Tab); write("hunter2"); key(Qt.Key_Tab); write("www.examplehub.org"); key(Qt.Key_Return); },
              until: () => Vault.logins.length === 1 && named("Edit"), check: () => is([Vault.logins[0].title, Vault.logins[0].user, Vault.logins[0].url, Vault.logins[0].short, Vault.logins[0].has], ["Example Hub", "violet", "www.examplehub.org", true, true]) },
            { name: "... it says that the password is short, and does not show it", check: () => (named("This password is short. Edit, and the dice make a better one.") && !named("hunter2")) ? true : "?" },
            { name: "... the eye shows it", run: () => click(icon(FilesText.iconEye)), until: () => named("hunter2") },
            { name: "... Ctrl+C copies it, as a secret and only for a while", run: () => key(Qt.Key_C, Qt.ControlModifier), until: () => { if (record === "") look("copy"); return there("hunter2"); }, check: () => s.notice.startsWith("Copied. In 30 seconds") || s.notice },
            { name: "... (how)", run: () => look("copy.args"), until: () => record !== "", check: () => (record.includes("--sensitive") && record.includes("--foreground") && !record.includes("hunter2")) || record },
            { name: "Enter changes it; the dice make a long one", run: () => { key(Qt.Key_Return); }, until: () => named("Edit the login") },
            { name: "... (dice)", run: () => click(icon(Theme.glyph(0xF076E))), until: () => named("Another one") && seen(root, i => i.echoMode !== undefined && String(i.text).length === 20) },
            { name: "... Ctrl+S saves, the old one is kept", run: () => key(Qt.Key_S, Qt.ControlModifier), until: () => named("Earlier passwords: 1") && Vault.logins[0].short === false },
            { name: "... (what is saved)", run: () => ask("login", { login: Vault.logins[0].id, plain: true }), until: () => asked !== null, check: () => is([asked.d.password.length, asked.d.old[0].password, asked.d.title], [20, "hunter2", "Example Hub"]) },
            { name: "Esc leaves the form without saving", run: () => { key(Qt.Key_Return); }, until: () => named("Edit the login") },
            { name: "... (left)", run: () => { write("xx"); key(Qt.Key_Escape); }, until: () => named("Edit"), check: () => is(Vault.logins[0].title, "Example Hub") },
            { name: "Ctrl+N: a login needs a name", run: () => key(Qt.Key_N, Qt.ControlModifier), until: () => named("What it is for") },
            { name: "... (refused)", run: () => key(Qt.Key_Return), until: () => named("It needs a name.") },
            { name: "... Cancel", run: () => click(named("Cancel")), until: () => !named("What it is for"), check: () => is(Vault.logins.length, 1) },
            { name: "the list of another manager is taken in", run: () => click(named("Import")), until: () => named("The passwords are in the vault"), check: () => is([said, Vault.logins.map(l => l.title)], ["open", ["Example Hub", "Example Hub", "Old, mail"]]) },
            { name: "... and says what came", check: () => seen(root, i => String(i.text).startsWith("2 new, 0 were there already")) ? true : String(seen(root, i => String(i.text).includes("were there already"))?.text) },
            { name: "... the file goes only when that is wanted", run: () => click(named("Delete the file")), until: () => s.notice === "The file is deleted.", check: () => named("The passwords are in the vault") === null },
            { name: "a password with quotes and commas came over well", run: () => ask("login", { login: Vault.logins.find(l => l.title === "Old, mail").id, plain: true }), until: () => asked !== null, check: () => is([asked.d.password, asked.d.note, asked.d.url], ["pass,with \"quotes\"", "two\nlines", "https://old.example.org/login"]) },
            { name: "the search finds by name, user and website", run: () => { key(Qt.Key_F, Qt.ControlModifier); write("old.ex"); }, until: () => pg.rows.length === 1, check: () => is(pg.rows[0].title, "Old, mail") },
            { name: "... Esc shows all again", run: () => { root.focusView(); key(Qt.Key_Escape); }, until: () => pg.rows.length === 3 },
            { name: "the arrows go through the list", run: () => { pg.chosen = ""; key(Qt.Key_Down); key(Qt.Key_Down); key(Qt.Key_Down); key(Qt.Key_Down); }, check: () => is(pg.row.title, "Old, mail") },
            { name: "Delete asks first", run: () => key(Qt.Key_Delete), until: () => named("Delete “Old, mail”?") },
            { name: "... Esc: nothing happens", run: () => key(Qt.Key_Escape), until: () => !named("Delete “Old, mail”?"), check: () => is(Vault.logins.length, 3) },
            { name: "... Enter: gone, and only this one", run: () => { key(Qt.Key_Delete); key(Qt.Key_Return); }, until: () => Vault.logins.length === 2, check: () => is(Vault.logins.map(l => l.title), ["Example Hub", "Example Hub"]) },
            { name: "a double click on a row copies its password", run: () => click(seen(root, i => i.text === "Example Hub" && i.font.pixelSize !== 17), true), until: () => s.notice.startsWith("Copied. In 30 seconds") },
            // ---- 2FA codes
            { name: "the page of the codes is empty at first", run: () => click(named("2FA codes")), until: () => s.page === "codes" && named("Type a key") && Vault.have.codes === true, check: () => is(Vault.codes.length, 0) },
            { name: "a key is typed: Enter goes from field to field", run: () => { click(named("Type a key")); write("Example Mail"); key(Qt.Key_Return); write("violet"); key(Qt.Key_Return); write("not a key 1"); key(Qt.Key_Return); }, until: () => seen(root, i => String(i.text).startsWith("That is no key")) },
            { name: "... with gaps and small letters it is fine", run: () => { key(Qt.Key_A, Qt.ControlModifier); write("krsx g5ct mvrx ezlu krsx g5ct mvrx ezlu"); key(Qt.Key_Return); }, until: () => Vault.codes.length === 1 && !named("Key"), check: () => /^\d{6}$/.test(Vault.codes[0].code) && s.notice !== "This code was there already." || s.notice },
            { name: "... there is one, not two", run: () => ask("codes", {}), until: () => asked !== null, check: () => is(asked.d.codes.length, 1) },
            { name: "a click copies the code", run: () => click(seen(root, i => i.text === "Example Mail")), until: () => { if (record !== Vault.codes[0].code) look("copy"); return record === Vault.codes[0].code; } },
            { name: "F2 gives it another name", run: () => key(Qt.Key_F2), until: () => named("Rename") },
            { name: "... (saved)", run: () => { write("Mail"); key(Qt.Key_Return); key(Qt.Key_Return); }, until: () => Vault.codes[0].issuer === "Mail" && !named("Rename"), check: () => is(Vault.codes[0].name, "violet") },
            { name: "the QR picture for another phone", run: () => click(icon(Theme.glyph(0xF0432))), until: () => seen(root, i => i.most !== undefined && i.rows.length > 20) },
            { name: "... Esc closes it", run: () => key(Qt.Key_Escape), until: () => !seen(root, i => i.most !== undefined && i.rows.length > 20) },
            { name: "Delete asks, and says what that means", run: () => key(Qt.Key_Delete), until: () => seen(root, i => String(i.text).startsWith("Turn off 2FA at the website first.")) },
            { name: "... (deleted)", run: () => click(named("Delete")), until: () => Vault.codes.length === 0 && named("Read from the screen") },
            // ---- notes
            { name: "the page of the notes is empty at first", run: () => click(named("Notes")), until: () => s.page === "notes" && Vault.have.notes === true && named("New note"), check: () => is(Vault.notes.length, 0) },
            { name: "a new note in a folder: it can be written at once", run: () => { click(named("New note")); write("Work/Plan"); key(Qt.Key_Return); }, until: () => pg.path === "/Notes/Work/Plan.md" && pg.writing, check: () => is(Vault.notes.length <= 1, true) },
            { name: "... Enter goes on with a list; it is saved by itself", run: () => { write("# Plan"); key(Qt.Key_Return); key(Qt.Key_Return); write("- [ ] milk"); key(Qt.Key_Return); write("eggs"); key(Qt.Key_Return); key(Qt.Key_Return); write("Ask [[Kim]]."); }, until: () => Vault.notes.length === 1 && !pg.dirty && pg.body.endsWith("[[Kim]]."), check: () => is(pg.body, "# Plan\n\n- [ ] milk\n- [ ] eggs\nAsk [[Kim]].") },
            { name: "... (in the vault)", run: () => ask("note", { path: pg.path }), until: () => asked !== null, check: () => is(asked.d.text, "# Plan\n\n- [ ] milk\n- [ ] eggs\nAsk [[Kim]].") },
            { name: "Esc: reading, with links and boxes", run: () => key(Qt.Key_Escape), until: () => !pg.writing && seen(root, i => i.draw !== undefined && String(i.text).includes('href="note:Kim"') && String(i.text).includes('href="box:1"')) },
            { name: "a box is ticked", run: () => pg.follow("box:1"), until: () => pg.body.includes("- [x] eggs") && pg.body.includes("- [ ] milk"), check: () => seen(root, i => i.draw !== undefined).text.includes("☑") },
            { name: "a link to a note that is not there makes it", run: () => pg.follow("note:Kim"), until: () => pg.path === "/Notes/Kim.md" && pg.writing },
            { name: "... and one to a note that is there shows it", run: () => { write("Works at [[Plan]]."); key(Qt.Key_Escape); pg.follow("note:Plan"); }, until: () => pg.path === "/Notes/Work/Plan.md" && !pg.writing },
            { name: "a website opens in the browser", run: () => { pg.follow("https://example.org/y"); }, until: () => { if (record !== "https://example.org/y") look("open"); return record === "https://example.org/y"; } },
            { name: "... nothing but a website does", run: () => { pg.follow("file:///etc/passwd"); pg.follow("javascript:1"); }, until: () => runner.waited > 500 && (record === "" || !reader.running), check: () => { look("open"); return true; } },
            { name: "... (it was not started again)", until: () => record !== "", check: () => is(record, "https://example.org/y") },
            { name: "another name: the links follow", run: () => { key(Qt.Key_F2); }, until: () => named("Links to this note in the others follow.") },
            { name: "... (renamed)", run: () => { key(Qt.Key_A, Qt.ControlModifier); write("Work/Big plan"); key(Qt.Key_Return); }, until: () => pg.path === "/Notes/Work/Big plan.md" && !named("Links to this note in the others follow.") },
            { name: "... (the other one)", run: () => ask("note", { path: "/Notes/Kim.md" }), until: () => asked !== null, check: () => is(asked.d.text, "Works at [[Big plan]].") },
            { name: "the search looks into the texts", run: () => { key(Qt.Key_F, Qt.ControlModifier); write("milk"); }, until: () => Vault.notes.length === 1, check: () => is(Vault.notes[0].name, "Big plan") },
            { name: "... (all again)", run: () => { root.focusView(); key(Qt.Key_Escape); }, until: () => Vault.notes.length === 2 },
            { name: "the note of today", run: () => click(named("Today")), until: () => pg.path === "/Notes/" + V.daily(new Date()) + ".md" && pg.writing },
            { name: "what was typed a moment before the vault is locked is saved", run: () => { write("last words"); s.lockVault(""); }, until: () => s.vaultState === "locked" && s.lockPage && field() },
            { name: "... (open again)", run: () => { write("@PASSWORD@"); key(Qt.Key_Return); }, until: () => Vault.open && Vault.notes.length === 3 },
            { name: "... (there)", run: () => ask("note", { path: "/Notes/" + V.daily(new Date()) + ".md" }), until: () => asked !== null, check: () => is(asked.d.text, "last words") },
            { name: "Delete asks", run: () => { pg.show("/Notes/Kim.md"); }, until: () => pg.path === "/Notes/Kim.md" },
            { name: "... (deleted)", run: () => { key(Qt.Key_Delete); key(Qt.Key_Return); }, until: () => Vault.notes.length === 2 && pg.path === "" },
            { name: "Backspace leaves the page: the files of the vault", run: () => key(Qt.Key_Backspace), until: () => s.page === "" && s.area === "vault" },
            // ---- the card that types
            { name: "the card finds the login of the window by its title", run: () => { s.leave && s.enter(null); s.shown = false; root.card = "type"; }, until: () => Vault.logins.length === 2 && named("fits the window") && seen(root, i => i.press !== undefined).row !== null,
              check: () => { const c = seen(root, i => i.press !== undefined); return is([c.row.title, c.kind], ["Example Hub", "both"]); } },
            { name: "... Enter goes down: nothing yet", run: () => { said = null; ev.keyPress(Qt.Key_Return, Qt.NoModifier, -1); }, check: () => is(said, null) },
            { name: "... it comes up: now", run: () => ev.keyRelease(Qt.Key_Return, Qt.NoModifier, -1), until: () => said !== null, check: () => is(said, ["Example Hub", "both", false]) },
            { name: "... Ctrl+Enter: only when both are up", run: () => { said = null; ev.keyPress(Qt.Key_Control, Qt.NoModifier, -1); ev.keyPress(Qt.Key_Return, Qt.ControlModifier, -1); ev.keyRelease(Qt.Key_Return, Qt.NoModifier, -1); }, check: () => is(said, null) },
            { name: "... (up)", run: () => ev.keyRelease(Qt.Key_Control, Qt.NoModifier, -1), until: () => said !== null, check: () => is(said, ["Example Hub", "both", true]) },
            { name: "Tab: only the name, then only the password", run: () => { said = null; key(Qt.Key_Tab); key(Qt.Key_Tab); key(Qt.Key_Return); }, until: () => said !== null, check: () => is(said, ["Example Hub", "password", false]) },
            { name: "letters search; without a hit Enter does nothing", run: () => { said = null; write("zzz"); key(Qt.Key_Return); }, until: () => named("Nothing found."), check: () => is(said, null) },
            { name: "Esc closes it", run: () => key(Qt.Key_Escape), until: () => said === "closed" },
            { name: "a window that fits nothing: nothing is chosen", run: () => { root.card = ""; root.win = { address: "0x2", class: "foot", title: "~" }; said = null; root.card = "type"; }, until: () => seen(root, i => i.press !== undefined)?.rows.length === 2,
              check: () => { const c = seen(root, i => i.press !== undefined); return is([c.row, c.what], [null, "password"]); } },
            { name: "... Enter does nothing then", run: () => key(Qt.Key_Return), check: () => is(said, null) },
            { name: "... Down and Enter type the password only: it is a terminal", run: () => { key(Qt.Key_Down); key(Qt.Key_Return); }, until: () => said !== null, check: () => is(said, ["Example Hub", "password", false]) },
            { name: "a click types, too", run: () => { said = null; click(seen(root, i => i.text === "Example Hub")); }, until: () => said !== null, check: () => is(said.slice(1), ["password", false]) },
            { name: "no window: copy", run: () => { root.card = ""; root.win = null; root.card = "type"; }, until: () => named("Copy a password") && !named("Name and password") },
            { name: "... Enter copies the password, not name and password", run: () => { said = null; write("hub"); key(Qt.Key_Return); }, until: () => said !== null, check: () => is(said, ["Example Hub", "password", false]) },
            // ---- the QR codes on the screen
            { name: "the vault is locked", run: () => { root.card = ""; s.lockVault(""); }, until: () => !Vault.open && s.vaultState === "locked" },
            { name: "the helper reads the codes on the screen without its password", run: () => ask("scan", { screens: [] }), until: () => asked !== null, check: () => is(asked.d.found.map(f => f.kind), ["code", "link"]) },
            { name: "the card shows them", run: () => { fake.found = asked.d.found; root.card = "qr"; }, until: () => named("Save in the vault") },
            { name: "... to save one it asks for the password first", run: () => click(named("Save in the vault")), until: () => named("Password of the vault") },
            { name: "... then it is saved and the code is there", run: () => { write("@PASSWORD@"); key(Qt.Key_Return); }, until: () => named("Saved in the vault.") && Vault.codes.length === 1 && named(V.spaced(Vault.codes[0].code)), check: () => is([Vault.codes[0].issuer, Vault.codes[0].name], ["Example Hub", "violet"]) },
            { name: "... the login of the same name has it now", run: () => Vault.read("logins"), until: () => Vault.logins.some(l => l.code) },
            { name: "after a password the card has the code first", run: () => { root.card = ""; root.win = { address: "0x1", class: "zen", title: "Example Hub" }; Vault.remember(root.win, Vault.logins.find(l => l.code).id, "both"); root.card = "type"; }, until: () => seen(root, i => i.press !== undefined)?.kind === "code" },
            { name: "... what is searched there is a login again", run: () => write("hub"), until: () => seen(root, i => i.press !== undefined)?.kind === "both" },
            { name: "... and in another window, too", run: () => { root.card = ""; root.win = { address: "0x3", class: "zen", title: "Example Hub" }; root.card = "type"; }, until: () => seen(root, i => i.press !== undefined)?.rows.length === 2, check: () => { const c = seen(root, i => i.press !== undefined); return is([c.row.title, c.kind], ["Example Hub", "both"]); } },
            { name: "... typed by the helper itself", run: () => { record = ""; ask("type", { login: Vault.logins.find(l => l.code).id, what: "both", enter: true }); }, until: () => { if (record === "") look("type"); return asked !== null && record !== ""; }, check: () => /^violet\t.+\n$/.test(record) || JSON.stringify(record) }
        ]
    }
    function focusView() { page.item.forceActiveFocus(); }
    Component.onCompleted: focusView()
}
'''


def flow_files(root, password):
    rec = tools(root)
    text = FLOW
    for k, v in (('@REC@', rec), ('@HOME@', os.path.join(root, 'home')), ('@PASSWORD@', password)):
        text = text.replace(k, v)
    return {'FlowRunner.qml': RUNNER, 'VaultFlow.qml': text}
