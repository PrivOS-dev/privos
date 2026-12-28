pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Services.Mpris
import "media.js" as M

// Music and videos that a program plays (MPRIS: Zen, Spotify, VLC, ...): the title for the bar, pause and next for the bar and for the keys of
// the keyboard. Covers are not shown: they would have to be loaded, and a picture from a web page has no business in the program that locks the screen.
Singleton {
    id: root

    property string last: ""                                // the player that played last (its name on the bus)
    readonly property var players: Mpris.players.values
    readonly property var list: players.map(p => ({ name: p.dbusName, playing: p.isPlaying, stopped: p.playbackState === MprisPlaybackState.Stopped, line: root.lineOf(p) }))
    readonly property int index: M.pick(list, last)
    readonly property var player: index >= 0 ? players[index] : null
    readonly property bool playing: player !== null && player.isPlaying
    readonly property string line: index >= 0 ? list[index].line : ""
    readonly property bool hidden: player !== null && root.hides(player)
    readonly property string title: player ? (hidden ? I18n.tr("The app is locked.") : M.clean(player.trackTitle)) : ""
    readonly property string artist: player && !hidden ? M.clean(player.trackArtist) : ""
    readonly property string program: player ? M.clean(player.identity) : ""
    readonly property bool shown: player !== null && line !== "" && Prefs.get("showMusic", true)

    // whoever starts to play is the one that the keys mean from now on
    Instantiator {
        model: Mpris.players
        delegate: Connections {
            required property var modelData
            target: modelData
            function onIsPlayingChanged() { if (modelData.isPlaying) root.last = modelData.dbusName; }
            Component.onCompleted: if (modelData.isPlaying) root.last = modelData.dbusName
        }
    }

    // what a locked app plays is nobody's business: only its name (AppLock.qml). The keys work all the same
    function hides(p) { return AppLock.lockedOne(p.desktopEntry, p.identity) !== ""; }
    function lineOf(p) { const l = M.line(p.trackTitle, p.trackArtist); return l !== "" && hides(p) ? M.clean(p.identity) : l; }

    function choose(p) { last = p.dbusName; }
    function toggle() { if (player && player.canTogglePlaying) player.togglePlaying(); }
    function pause() { for (const p of players) if (p.isPlaying && p.canPause) p.pause(); }
    function next() { if (player && player.canGoNext) player.next(); }
    function previous() { if (player && player.canGoPrevious) player.previous(); }
    function stop() { if (player && player.canControl) player.stop(); }
}
