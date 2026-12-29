import QtQuick
import Quickshell
import Quickshell.Io
import "portal.js" as Ask

// What an app from Flathub asks the desktop for: which file it may have, where it may save one, which program shall open something, whether it may see the
// screen, or whether it may do something. The app asks xdg-desktop-portal, that asks privos-portal (branding/portal), and that asks here: every question is a connection of its own to the
// socket below, one line of JSON comes in and one goes back. When the connection ends (the app is gone, or does not want it any more), so does the window.
Scope {
    id: root
    property var open: []                    // the numbers of the questions that have no answer yet
    property var asked: ({})                 // number -> { line, q }
    property int count: 0
    property var last: ({})                  // app -> the folder of its last file (as long as this shell runs)

    function add(line, text) {
        const q = Ask.read(text);
        if (q === null) { line.connected = false; return; }
        if (q.kind === "casting") { Casting.add(line, q); return; }          // (no question: it sees the screen now, and this lasts as long)
        asked[++count] = { line: line, q: q };
        open = open.concat([count]);
    }
    function drop(line) { open = open.filter(n => asked[n].line !== line); Casting.drop(line); }
    function answer(n, o) {
        if (open.indexOf(n) < 0) return;
        const line = asked[n].line;
        line.write((typeof o === "string" ? o : JSON.stringify(o)) + "\n");
        line.flush();
        drop(line);
    }

    // the shell itself wants to have a file chosen (Vault.qml: the list of passwords of a browser)
    Connections {
        target: Vault
        function onChoose(question, done) {
            root.add({ connected: true, flush: () => {}, write: text => { const o = JSON.parse(text); if (o.response === 0) done(o.paths[0]); } }, question);
        }
    }

    SocketServer {
        active: true
        path: Quickshell.env("XDG_RUNTIME_DIR") + "/privos-portal"
        handler: Socket {
            id: line
            onConnectedChanged: if (!connected) root.drop(line)
            parser: SplitParser { onRead: text => root.add(line, text) }
        }
    }

    Variants {
        model: root.open
        Scope {
            id: one
            required property var modelData
            property var q: null
            readonly property bool files: q !== null && ["open", "save", "files"].indexOf(q.kind) >= 0
            property bool shown: false                      // Files is locked with the PIN: that covers what is seen here, too
            function done(o) { root.answer(one.modelData, o); }
            function locked() { return one.files && AppLock.isLocked("privos-files"); }

            Component.onCompleted: {
                one.q = root.asked[one.modelData].q;
                if (!locked()) one.shown = true;
                else if (Session.locked) one.done({ response: 1 });
                else AppLock.ask("privos-files", () => { one.shown = true; });
            }
            Component.onDestruction: delete root.asked[one.modelData]
            Connections {
                target: AppLock
                // (later: a right answer first ends the question and then unlocks)
                function onAskingChanged() { Qt.callLater(() => { if (!one.shown && AppLock.asking === "" && one.locked()) one.done({ response: 1 }); }); }
                function onOpenChanged() { if (one.shown && one.locked()) one.done({ response: 1 }); }
            }

            LazyLoader {
                active: one.shown && one.files
                FloatingWindow {
                    title: "PrivOS Choose"            // Hyprland's window rule (hyprland.lua) floats and centres the window by this title
                    implicitWidth: Math.min(1040, (Screens.focusedScreen?.width ?? 1040) - 48)
                    implicitHeight: Math.min(680, (Screens.focusedScreen?.height ?? 720) - 96)
                    minimumSize: Qt.size(680, 440)
                    color: Theme.bg
                    onClosed: one.done({ response: 1 })
                    Component.onCompleted: Session.choosing++
                    Component.onDestruction: Session.choosing--

                    FilesStore {
                        id: files
                        pick: Ask.pick(one.q, DesktopEntries.applications.values.find(a => a.id === one.q.app) ?? null, root.last[one.q.app] ?? "", s => I18n.tr(s))
                        onPicked: paths => {
                            root.last[one.q.app] = files.parentOf(paths[0]);
                            one.done(Ask.answer(files.pick, paths, files.pickFilter, files.pickChosen));
                        }
                    }
                    FilesView { anchors.fill: parent; store: files; onCancelled: one.done({ response: 1 }) }
                }
            }
            LazyLoader {
                active: one.shown && one.q.kind === "cast"
                FloatingWindow {
                    title: "PrivOS Question"
                    implicitWidth: 768
                    implicitHeight: cast.implicitHeight
                    minimumSize: Qt.size(768, cast.implicitHeight)
                    maximumSize: Qt.size(768, cast.implicitHeight)
                    color: Theme.bg
                    onClosed: one.done({ response: 1 })
                    CastCard { id: cast; anchors.fill: parent; q: one.q; onAnswered: o => one.done(o) }
                }
            }
            LazyLoader {
                active: one.shown && !one.files && one.q.kind !== "cast"
                FloatingWindow {
                    title: "PrivOS Question"
                    implicitWidth: 460
                    implicitHeight: card.implicitHeight
                    minimumSize: Qt.size(460, card.implicitHeight)
                    maximumSize: Qt.size(460, card.implicitHeight)
                    color: Theme.bg
                    onClosed: one.done({ response: 1 })
                    PortalCard { id: card; anchors.fill: parent; q: one.q; onAnswered: o => one.done(o) }
                }
            }
        }
    }
}
