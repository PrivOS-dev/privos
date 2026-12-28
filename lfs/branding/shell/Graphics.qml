pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// Who draws the desktop, the graphics card or the processor (docs/HARDWARE.md)? privos-graphics, the root side, has tried the card at the start of the computer
// and says in /run/privos/graphics.json what came out. privos-session has started this desktop accordingly, and leaves a note when it had to start it again.
Singleton {
    id: root

    property var info: ({})                                            // what the root side says
    readonly property bool byCard: Quickshell.env("PRIVOS_DRAW") === "card"      // who draws this desktop
    readonly property var cards: (info.cards ?? []).filter(c => (c.name ?? "") !== "")
    readonly property bool capable: (info.cards ?? []).some(c => (c.render ?? "") !== "")      // there is a card that could draw
    readonly property bool wanted: (info.want ?? "auto") !== "cpu"
    readonly property bool safe: info.why === "safe"                    // started without a graphics driver
    readonly property bool failed: !safe && info.state === "bad"
    property bool busy: false

    FileView {
        id: file
        path: "/run/privos/graphics.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: {
            try { root.info = JSON.parse(text()); } catch (e) { return; }     // (it is just being written)
            root.tellLater.restart();
        }
    }

    // why the processor draws, in words
    function reason(why) {
        switch (why) {
        case "none": return I18n.tr("This computer has no graphics card that can draw. That is normal in a virtual machine.");
        case "driver": return I18n.tr("PrivOS has no driver that can draw with this card.");
        case "safe": return I18n.tr("The computer was started with safe graphics, without the driver of the card.");
        case "wanted": return I18n.tr("You have chosen that.");
        case "crash": return I18n.tr("The driver of the card crashed in the test at the start.");
        case "failed": return I18n.tr("The driver of the card did not pass the test at the start.");
        case "wrong": return I18n.tr("The card drew a wrong picture in the test at the start.");
        case "hang": return I18n.tr("The card did not answer any more in the test at the start.");
        case "start": return I18n.tr("The desktop did not come up with the card.");
        case "crashed": return I18n.tr("The desktop crashed while the card drew it.");
        case "off": return I18n.tr("The computer was switched off while the card drew its first desktop. So it is not sure that the card can do it.");
        case "short": return I18n.tr("The first desktops that the card drew were ended at once. So it is not sure that there was a picture.");
        }
        return "";
    }

    // "auto": the card draws when it can, and gets another chance; "cpu": the processor. It counts from the next login on.
    function want(what) {
        if (tool.running) return;
        root.busy = true;
        tool.command = ["privos-gfxmode", what];
        tool.running = true;
    }
    Process { id: tool; onExited: { root.busy = false; file.reload(); } }

    // ---- what the owner has to know: once for every reason (not the guest of the Private session, who cannot change it)
    property var again: null                                            // {locked, why, draw}: the desktop was started again
    function say(title, body) {
        Quickshell.execDetached(["busctl", "--user", "call", "org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "Notify",
                                 "susssasa{sv}i", "PrivOS", "0", "", title, body, "0", "0", "12000"]);
    }
    readonly property Timer tellLater: Timer {
        interval: 2500                                                  // (the desktop is there, and the notifications as well)
        onTriggered: {
            const why = root.info.why ?? "", news = ["crash", "failed", "wrong", "hang", "start", "crashed", "off", "short"].indexOf(why) >= 0;
            const mark = (root.info.key ?? "") + " " + why;
            if (Role.priv) return;
            if (news && !root.byCard && Prefs.get("graphicsTold", "") !== mark) {
                Prefs.set("graphicsTold", mark);
                root.say(I18n.tr("The graphics card does not draw"), root.reason(why) + " " + I18n.tr("The processor draws the desktop now. More about it: Settings > Displays."));
            } else if (root.again !== null && root.again.why === "crash") {
                root.say(I18n.tr("The desktop has crashed"), I18n.tr("It was started again at once. What was open in windows is gone."));
            }
            root.again = null;
        }
    }
    // the note of privos-session. Whoever had locked the screen finds it locked (Hyprland shows nothing before that, see privos-session.c)
    FileView {
        path: (Quickshell.env("XDG_RUNTIME_DIR") ?? "") + "/privos-again"
        printErrors: false                                              // (almost always there is none)
        onLoaded: {
            try { root.again = JSON.parse(text()); } catch (e) { return; }
            Quickshell.execDetached(["rm", "-f", path]);
            if (root.again.locked && !Role.priv) Session.locked = true;
            root.tellLater.restart();
        }
    }
    function start() {}                                                 // (shell.qml: a singleton lives as soon as somebody calls it)
}
