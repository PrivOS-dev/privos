pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

// The memory was full, and privos-memguard (the root side, branding/src/privos-memguard.c) has ended the program that needed the most. It says which one in
// /run/privos/memory.json, for a minute and only to the user of that program: whoever sat in front of it wants to know where the window went.
Singleton {
    id: root

    property real told: 0

    FileView {
        path: "/run/privos/memory.json"
        watchChanges: true
        printErrors: false                                              // (it can be about a program of somebody else)
        onFileChanged: reload()
        onLoaded: {
            let n;
            try { n = JSON.parse(text()); } catch (e) { return; }
            const now = Date.now() / 1000;
            if (!n.at || now - n.at > 60 || n.at - root.told < 8) return;       // (many tabs, one after the other: one notice)
            root.told = n.at;
            const size = n.mb >= 1000 ? (n.mb / 1024).toFixed(1) + " GB" : n.mb + " MB";
            root.say(I18n.tr("The memory was full"), (n.tab ? I18n.tr("A tab of %1 was closed. It needed the most: %2.") : I18n.tr("%1 was ended. It needed the most: %2.")).arg(n.name).arg(size));
        }
    }
    function say(title, body) {
        Quickshell.execDetached(["busctl", "--user", "call", "org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "Notify",
                                 "susssasa{sv}i", "PrivOS", "0", "", title, body, "0", "0", "12000"]);
    }
    function start() {}                                                 // (shell.qml: a singleton lives as soon as somebody calls it)
}
