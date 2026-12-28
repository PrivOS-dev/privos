pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Hyprland

// Starts the programs of the desktop: every one in a control group of its own (privos-run), so that the firewall, the net watcher and the app lock
// know which app a connection or a window belongs to. An app that is locked asks for the PIN first.
Singleton {
    id: root

    readonly property string home: Quickshell.env("HOME") ?? "/"

    // id: the name of the launcher entry; again: start it even if it runs already behind the lock (it has a file or an address to open)
    function run(id, command, folder, again) {
        const go = () => Quickshell.execDetached({ command: ["privos-run", id, "--"].concat(command), workingDirectory: folder || root.home });
        if (!AppLock.isLocked(id)) { go(); return; }
        const runs = AppLock.windows[id] > 0;
        AppLock.ask(id, runs && !again ? null : go);
    }

    // brings a window to the front: "title:^Name$", "class:^name$" or "address:0x..."
    function front(which) { Hyprland.dispatch("hl.dsp.focus({ window = " + JSON.stringify(which) + " })"); }

    function entry(e) {
        const command = [];
        for (let i = 0; i < e.command.length; ++i) command.push(e.command[i]);
        // (programs for the terminal: windows of the one kitty process that all terminals share)
        if (e.runInTerminal) run("kitty", ["kitty", "--single-instance"].concat(command), e.workingDirectory, true);
        else run(e.id, command, e.workingDirectory, false);
    }
}
