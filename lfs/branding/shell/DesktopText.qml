import QtQuick
import Quickshell
import Quickshell.Io

// The text at the right edge of the empty desktop: a short help, or your own text from ~/.config/privos/text.txt (a line of --- is
// drawn as a line, the first line is the title). DesktopCards.qml puts it on the screen.
Rectangle {
    id: card

    readonly property string mono: "Terminess Nerd Font Mono"
    property int maxHeight: 2000
    property string own: ""

    color: Qt.rgba(0, 0, 0, 0.82)
    border { width: 1; color: Theme.edge }
    radius: Theme.radius
    implicitWidth: 352
    implicitHeight: Math.min(maxHeight, lines.height + 34)
    clip: true

    function reload() { file.reload(); }
    FileView {
        id: file
        path: Prefs.dir + "/text.txt"
        printErrors: false                      // no text of your own is normal
        onLoaded: card.own = text().substring(0, 8000)
        onLoadFailed: card.own = ""
    }

    // pieces: a string is a paragraph, "---" a line, a pair is a key and what it does. (the Private session has no apps to install, no vault and no lock)
    readonly property var notPrivate: ["super + a", "super + p", "super + l"]
    readonly property var help: [
        I18n.tr("SHORT HELP"), "---",
        ["super", I18n.tr("find and start programs")],
        ["super + enter", I18n.tr("terminal")],
        ["super + a", I18n.tr("apps: install programs")],
        ["super + e", I18n.tr("files and the vault")],
        ["super + p", I18n.tr("type a password")],
        ["super + ,", I18n.tr("settings")],
        ["super + q", I18n.tr("close the window")],
        ["super + 1 … 5", I18n.tr("other workspace")],
        ["super + l", I18n.tr("lock the screen")],
        ["print", I18n.tr("picture of the screen")], "---",
        I18n.tr("Everything goes through Tor. The shield in the bar is green when it is connected. It is slower than usual, and some websites refuse it."), "---",
        Role.priv ? I18n.tr("This is a Private session: everything in it is erased when it ends.")
                  : I18n.tr("Secret files belong in the vault: open Files and set it up. Without its password nobody can read them."), "---",
        I18n.tr("Settings, Appearance: another picture or colour, or hide this text.")
    ].filter(p => !Role.priv || typeof p === "string" || notPrivate.indexOf(p[0]) < 0)
    readonly property var pieces: own.trim() === "" ? help : own.replace(/\r/g, "").trim().split(/\n/).reduce((all, l) => {
        if (/^\s*[-─=]{3,}\s*$/.test(l)) all.push("---");
        else if (all.length > 0 && typeof all[all.length - 1] === "string" && all[all.length - 1] !== "---" && all.length > 1) all[all.length - 1] += "\n" + l;
        else all.push(l);
        return all;
    }, [])

    Column {
        id: lines
        x: 18
        y: 16
        width: parent.width - 36
        spacing: 0
        Repeater {
            model: card.pieces
            Item {
                id: piece
                required property var modelData
                required property int index
                readonly property bool pair: typeof modelData !== "string"
                readonly property bool rule: modelData === "---"
                width: lines.width
                height: rule ? 21 : pair ? 18 : words.implicitHeight
                Rectangle { visible: piece.rule; width: parent.width; height: 1; y: 10; color: Theme.line }
                T {
                    id: words
                    visible: !piece.rule && !piece.pair
                    width: parent.width
                    text: visible ? piece.modelData : ""
                    wrapMode: Text.Wrap
                    lineHeight: 1.12
                    color: piece.index === 0 ? Theme.accent : Theme.text
                    font { family: card.mono; pixelSize: 14; bold: piece.index === 0 }
                }
                T { visible: piece.pair; text: piece.pair ? piece.modelData[0] : ""; color: Theme.accent; font { family: card.mono; pixelSize: 14 } height: 18 }
                T { visible: piece.pair; x: 112; width: parent.width - x; elide: Text.ElideRight; text: piece.pair ? piece.modelData[1] : ""; color: Theme.sub; font { family: card.mono; pixelSize: 14 } height: 18 }
            }
        }
    }
}
