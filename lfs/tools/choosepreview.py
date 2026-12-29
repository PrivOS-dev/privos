"""The windows in which an app asks for something (branding/shell/Portal.qml), for shellpreview.py: what the app asks (as branding/portal/privos-portal.c sends it),
and a scripted run through the choosing (scenario "choose-flow") against the real helper of the Files window."""
import json

CHAT = {'app': 'discord', 'title': 'Upload a File'}
PICTURES, NOTES = ['Pictures', [[1, 'image/*']]], ['Text', [[0, '*.txt'], [0, '*.md']]]
# (@HOME@ is the made-up home folder)
ASKS = {
    'choose': dict(CHAT, kind='open', multiple=True, filters=[PICTURES, NOTES], current_filter=PICTURES, current_folder='@HOME@/Pictures'),
    'choose-save': {'kind': 'save', 'app': 'vim', 'title': 'Save As', 'current_name': 'report-2027.txt', 'current_folder': '@HOME@/Documents', 'filters': [NOTES],
                    'choices': [['encoding', 'Character encoding', [['utf8', 'Unicode (UTF-8)'], ['latin1', 'Western']], 'utf8'], ['backup', 'Keep a backup', [], 'true']]},
    'choose-folder': {'kind': 'open', 'app': 'mpv', 'title': 'Where is your music?', 'directory': True},
    'choose-files': {'kind': 'files', 'app': 'discord', 'files': ['notes.txt', 'notes.txt', 'cat.png'], 'current_folder': '@HOME@/Documents', 'accept_label': '_Save all'},
    'choose-app': {'kind': 'app', 'app': 'discord', 'apps': ['zen.desktop', 'vim.desktop', 'gimp.desktop'], 'last_choice': 'vim', 'uri': 'https://example.org/a/page?of=something', 'content_type': 'x-scheme-handler/https'},
    'choose-app-none': {'kind': 'app', 'app': 'discord', 'apps': [], 'filename': 'drawing.cdr', 'content_type': 'application/x-cdr'},
    'choose-access': {'kind': 'access', 'app': 'discord', 'title': 'Allow Discord to run in the background?', 'subtitle': 'Discord wants to start with the computer.', 'body': 'You can change this later.',
                      'grant_label': '_Allow', 'deny_label': '_Do not allow', 'choices': [['start', 'Start with the computer', [], 'false']]},
    'choose-cast': {'kind': 'cast', 'app': 'discord', 'types': 3, 'screens': ['DP-1', 'HDMI-A-1'], 'windows': [
        {'id': '11', 'address': 'a1', 'class': 'zen', 'title': 'Timetable of the north line - Zen Browser'}, {'id': '12', 'address': 'a2', 'class': 'vim', 'title': 'notes.txt'},
        {'id': '13', 'address': 'a3', 'class': 'mpv', 'title': 'A film with a rather long name that does not fit into the tile'}, {'id': '14', 'address': 'a4', 'class': 'org.example.Unknown', 'title': ''}]},
    'choose-cast-one': {'kind': 'cast', 'app': '', 'types': 1, 'screens': ['eDP-1'], 'windows': []},
    'choose-cast-none': {'kind': 'cast', 'app': 'discord', 'types': 2, 'screens': ['eDP-1'], 'windows': []},
}

VIEW = '''import QtQuick
import Quickshell
import "portal.js" as Ask
Item {
    id: p
    property string line
    property bool on: true                 // (false for a moment: the next question gets a window of its own, as in Portal.qml)
    property string last: ""
    property var q: Ask.read(line)
    readonly property bool files: ["open", "save", "files"].indexOf(q.kind) >= 0
    property alias store: view.item
    property var said: null
    Loader {
        id: view
        active: p.on && p.files
        sourceComponent: FilesStore {
            pick: Ask.pick(p.q, DesktopEntries.applications.values.find(a => a.id === p.q.app) ?? null, p.last, s => I18n.tr(s))
            onPicked: paths => { p.last = parentOf(paths[0]); p.said = Ask.answer(pick, paths, pickFilter, pickChosen); }
        }
    }
    Loader { anchors.fill: parent; active: p.files && view.item !== null; sourceComponent: FilesView { store: view.item; onCancelled: p.said = { response: 1 } } }
    Rectangle {
        visible: p.q.kind === "cast"
        anchors.centerIn: parent
        width: 768; height: cast.implicitHeight
        color: Theme.bg
        border.color: Theme.line
        CastCard { id: cast; anchors.fill: parent; q: p.q.kind === "cast" ? p.q : null; onAnswered: o => p.said = o; Component.onCompleted: if (keys.length > 1) chosen = keys[1] }
    }
    Rectangle {
        visible: !p.files && p.q.kind !== "cast"
        anchors.centerIn: parent
        width: 460; height: card.implicitHeight
        color: Theme.bg
        border.color: Theme.line
        PortalCard { id: card; anchors.fill: parent; q: p.files || p.q.kind === "cast" ? null : p.q; onAnswered: o => p.said = o }
    }
}
'''

FLOW = r'''import QtQuick
import Quickshell
PreviewChoose {
    id: root
    property int at: -1
    property int waited: 0
    property int failed: 0
    property bool started: false
    readonly property var s: root.store
    readonly property string home: "@HOME@"
    function names() { return s.rows.map(r => r.name); }
    function has(n) { return names().indexOf(n) >= 0; }
    function take(list) { s.selected = s.rows.filter(r => list.indexOf(r.name) >= 0).map(r => r.path); }
    function ask(o) { root.said = null; root.on = false; root.line = JSON.stringify(Object.assign({ app: "discord" }, o)); root.on = true; }
    function there(dir) { return s !== null && s.loaded && !s.listing && s.path === dir; }
    function is(a, b) { return JSON.stringify(a) === JSON.stringify(b) || JSON.stringify(a) + " is not " + JSON.stringify(b); }
    readonly property var pictures: ["Pictures", [[1, "image/*"]]]
    readonly property var notes: ["Text", [[0, "*.TXT"], [1, "text/markdown"]]]
    readonly property var steps: [
        { name: "a picture: the folder it names is shown, with folders and pictures only", run: () => ask({ kind: "open", filters: [pictures, notes], current_folder: home + "/Documents" }), until: () => there(home + "/Documents"),
          check: () => is(names(), ["Letters", "Projects", "Recipes"]) },
        { name: "... nothing can be opened before something is chosen", check: () => s.pickReady === false },
        { name: "... a folder that is chosen opens", run: () => { take(["Letters"]); s.pickSubmit(); }, until: () => there(home + "/Documents/Letters"), check: () => is(names(), []) },
        { name: "... Pictures shows them", run: () => s.go("open", home + "/Pictures"), until: () => there(home + "/Pictures"), check: () => is(names(), ["lake.png", "sunset.png"]) },
        { name: "... only one can be chosen, with Ctrl as well", run: () => { s.clickRow(0, 0); s.clickRow(1, Qt.ControlModifier); }, check: () => is(s.pickable, [home + "/Pictures/sunset.png"]) },
        { name: "... the answer has the file and the kind that was looked at", run: () => s.pickSubmit(), until: () => root.said !== null,
          check: () => is(root.said, { response: 0, paths: [home + "/Pictures/sunset.png"], filter: 0, choices: [] }) },
        { name: "the next question begins where the last file was", run: () => ask({ kind: "open", multiple: true, filters: [pictures, notes], current_filter: notes }), until: () => there(home + "/Pictures"),
          check: () => is([s.pickFilter, names()], [1, ["todo-list.md"].filter(() => false)]) },
        { name: "... text files, by the end of the name (large or small) and by their kind", run: () => s.go("open", home + "/Documents"), until: () => there(home + "/Documents"),
          check: () => is(names(), ["Letters", "Projects", "Recipes", "notes.txt", "report-2026.txt", "todo.md"]) },
        { name: "... several can be chosen", run: () => { s.selectAll(); }, check: () => is(s.pickable.length, 3) },
        { name: "... and are given", run: () => s.pickSubmit(), until: () => root.said !== null, check: () => is([root.said.paths.length, root.said.filter], [3, 1]) },
        { name: "All files is always there and shows everything", run: () => { ask({ kind: "open", filters: [pictures] }); }, until: () => there(home + "/Documents"), check: () => is(s.pick.filters.map(f => f.name), ["Pictures", "All files"]) },
        { name: "... everything", run: () => { s.pickFilter = 1; }, until: () => there(home + "/Documents") && has("budget.csv"), check: () => has("holiday-plan.pdf") && !has(".hidden-settings") },
        { name: "... hidden files when asked", run: () => { s.showHidden = true; }, check: () => has(".hidden-settings") },
        { name: "... and the answer names no kind of the app", run: () => { take(["budget.csv"]); s.pickSubmit(); }, until: () => root.said !== null, check: () => is(root.said.filter, -1) },
        { name: "a search finds only what the app may get", run: () => { ask({ kind: "open", filters: [notes], current_folder: home }); }, until: () => there(home) },
        { name: "... (looking)", run: () => s.search("o"), until: () => s.results !== null,
          check: () => (s.results.some(r => r.name === "notes.txt") && s.results.some(r => r.name === "todo.md") && !s.results.some(r => /png|zip|pdf|mp3/.test(r.name))) || JSON.stringify(names()) },
        { name: "... and what it finds can be given", run: () => { take(["to-the-landlord.txt"]); s.pickSubmit(); }, until: () => root.said !== null, check: () => is(root.said.paths, [home + "/Documents/Letters/to-the-landlord.txt"]) },
        { name: "no kinds at all: everything is shown, there is nothing to choose between", run: () => ask({ kind: "open", current_folder: home + "/Documents" }), until: () => there(home + "/Documents"),
          check: () => is([has("budget.csv"), s.pick.filters.length], [true, 0]) },
        { name: "a folder: only folders are shown", run: () => ask({ kind: "open", directory: true, filters: [pictures], current_folder: home + "/Documents" }), until: () => there(home + "/Documents"), check: () => is(names(), ["Letters", "Projects", "Recipes"]) },
        { name: "... the one that is chosen", run: () => { take(["Recipes"]); s.pickSubmit(); }, until: () => root.said !== null, check: () => is(root.said.paths, [home + "/Documents/Recipes"]) },
        { name: "... or the one that is shown", run: () => ask({ kind: "open", directory: true, current_folder: home + "/Documents/Letters" }), until: () => there(home + "/Documents/Letters") },
        { name: "... (given)", run: () => s.pickSubmit(), until: () => root.said !== null, check: () => is(root.said.paths, [home + "/Documents/Letters"]) },
        { name: "save: the name of the app is there", run: () => ask({ kind: "save", current_name: "new.txt", current_folder: home + "/Documents", choices: [["enc", "Encoding", [["a", "A"], ["b", "B"]], "b"], ["bak", "Backup", [], ""]] }),
          until: () => there(home + "/Documents"), check: () => is([s.pickName, s.pickReady, s.pickChosen], ["new.txt", true, { enc: "b", bak: "false" }]) },
        { name: "... saved, with what else it wanted to know", run: () => { s.choose("bak", "true"); s.pickSubmit(); }, until: () => root.said !== null,
          check: () => is(root.said, { response: 0, paths: [home + "/Documents/new.txt"], filter: -1, choices: [["enc", "b"], ["bak", "true"]] }) },
        { name: "save: no name, no button", run: () => ask({ kind: "save", current_folder: home + "/Documents" }), until: () => there(home + "/Documents"), check: () => s.pickReady === false },
        { name: "... a file in the list lends its name", run: () => s.clickRow(names().indexOf("notes.txt"), 0), check: () => is(s.pickName, "notes.txt") },
        { name: "... a file that is there already: asks", run: () => s.pickSubmit(), until: () => s.dialog.kind !== "", check: () => (s.dialog.kind === "replace" && s.dialog.danger && root.said === null) || JSON.stringify(s.dialog) },
        { name: "... no: nothing is said", run: () => s.closeDialog(), check: () => root.said === null },
        { name: "... yes", run: () => s.pickSubmit(), until: () => s.dialog.kind === "replace" },
        { name: "... (replaced)", run: () => s.submitDialog(""), until: () => root.said !== null, check: () => is(root.said.paths, [home + "/Documents/notes.txt"]) },
        { name: "save: a name that is a path is refused", run: () => ask({ kind: "save", current_name: "../x", current_folder: home + "/Documents" }), until: () => there(home + "/Documents") },
        { name: "... (refused)", run: () => s.pickSubmit(), until: () => s.notice !== "", check: () => root.said === null && s.noticeTone === "bad" },
        { name: "... the name of a folder goes there", run: () => { s.pickName = "Letters"; s.pickSubmit(); }, until: () => there(home + "/Documents/Letters"), check: () => is([s.pickName, root.said], ["", null]) },
        { name: "save a file that has a place: that place, that name", run: () => ask({ kind: "save", current_file: home + "/Documents/Recipes/pancakes.txt" }), until: () => there(home + "/Documents/Recipes"), check: () => is(s.pickName, "pancakes.txt") },
        { name: "several files into a folder: names that are taken get a number", run: () => ask({ kind: "files", files: ["notes.txt", "notes.txt", "cat.png"], current_folder: home + "/Documents" }), until: () => there(home + "/Documents") },
        { name: "... (given)", run: () => s.pickSubmit(), until: () => root.said !== null, check: () => is(root.said.paths, ["notes (2).txt", "notes (3).txt", "cat.png"].map(n => home + "/Documents/" + n)) },
        { name: "a folder that is not there: the home folder", run: () => ask({ kind: "open", current_folder: "/nowhere/at/all" }), until: () => there(home), check: () => s.notice === "" || s.notice },
        { name: "a new folder can be made", run: () => { s.askNewFolder(); s.submitDialog("Fresh"); }, until: () => has("Fresh"), check: () => s.dialog.kind === "" }
    ]
    Timer {
        id: clock
        interval: 40; repeat: true; running: true
        onTriggered: {
            if (root.at < 0) root.at = 0;
            if (root.at >= root.steps.length) return;
            const st = root.steps[root.at];
            if (!root.started) {
                root.started = true;
                root.waited = 0;
                try { if (st.run) st.run(); } catch (e) { console.log("FLOW-FAIL " + st.name + " (run) " + e); root.failed++; }
                return;
            }
            let ok = false;
            try { ok = st.until ? st.until() : true; } catch (e) { ok = false; }
            root.waited += clock.interval;
            if (!ok && root.waited < 6000) return;
            let r = true;
            try { if (ok && st.check) r = st.check(); } catch (e) { r = String(e); }
            const good = ok && r === true;
            if (!good) root.failed++;
            console.log((good ? "FLOW-OK " : "FLOW-FAIL ") + st.name + (good ? "" : "  -- " + (ok ? r : "timed out: " + (root.s ? root.s.path + " " + JSON.stringify(root.names()) + " " + root.s.listError : "no store"))));
            root.at++;
            root.started = false;
            if (root.at >= root.steps.length) { console.log("FLOW-DONE failed=" + root.failed); Qt.quit(); }
        }
    }
}
'''


def files(sc, home):
    """-> {name of a QML file in the copy of the shell: its text}, what the scene shows"""
    bg = '        Rectangle { anchors.fill: parent; color: Theme.bg }\n'
    if sc == 'choose-flow':
        return {'PreviewChoose.qml': VIEW, 'ChooseFlow.qml': FLOW.replace('@HOME@', home)}, bg + '        ChooseFlow { anchors.fill: parent; line: \'{"kind": "open"}\' }\n'
    line = json.dumps(ASKS[sc]).replace('@HOME@', home)
    small = ASKS[sc]['kind'] in ('app', 'access')
    return {'PreviewChoose.qml': VIEW}, ('' if small else bg) + '        PreviewChoose { anchors.fill: parent; line: %s }\n' % json.dumps(line)
