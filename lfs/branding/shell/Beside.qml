pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Hyprland

// The Files window and the Apps window float in the middle of the screen, and a floating window is always above the others: a program
// that is started from there would come up BEHIND the window. So as soon as the program's window appears, the window that started it
// stops floating, and the two stand side by side. (Closed and opened again, it floats as before: hyprland.lua. Super+V changes it by hand.)
Singleton {
    id: root

    property string starter: ""              // the title of the window that has just started something; "" = nobody

    function expect(title) { root.starter = title; patience.restart(); }
    function forget() { root.starter = ""; patience.stop(); }

    Timer { id: patience; interval: 60000; onTriggered: root.starter = "" }        // (the first start of a big program can take a while)

    Connections {
        target: Hyprland
        function onRawEvent(event) {
            if (root.starter === "" || event.name !== "openwindow") return;
            if ((event.data.split(",")[2] ?? "") === "org.quickshell") return;      // a window of this shell (Settings, ...), not the program
            const title = root.starter;
            root.forget();
            Hyprland.dispatch('hl.dsp.window.float({ action = "disable", window = "title:^' + title + '$" })');
        }
    }
}
