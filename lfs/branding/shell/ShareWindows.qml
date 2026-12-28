import QtQuick
import Quickshell
import Quickshell.Io

// The windows "Photos from the phone" (`privos-shell phone [FOLDER]`, or Files) and "Send over Tor" (`privos-shell send FILE...`, or a right click in Files).
// Closing such a window closes the door behind it.
Scope {
    id: root
    readonly property alias phoneWindow: phone
    readonly property alias sendWindows: sends

    IpcHandler {
        target: "share"
        function phone(path: string): void { Sharing.askPhone("open", path); }
        function send(paths: string): void { Sharing.send(paths.split("\n").filter(p => p.startsWith("/"))); }
        // (for the tests)
        function state(): string {
            const p = phone.item?.view ?? null;
            return JSON.stringify({ phone: p === null ? null : { area: p.area, path: p.path, url: p.url, here: p.here, came: p.came, last: p.last, why: p.why },
                                    sends: sends.instances.map(s => ({ url: s.view.url, known: s.view.known, visited: s.view.visited, why: s.view.why })) });
        }
        function shut(): void { phone.item?.view.leave(); for (const s of sends.instances.slice()) s.view.closed(); }
    }

    LazyLoader {
        id: phone
        active: Sharing.phone !== null
        FloatingWindow {
            property alias view: phoneView
            title: "PrivOS Phone"              // Hyprland's window rule (hyprland.lua) floats and centres the window by this title
            visible: !phoneView.leaving
            implicitWidth: 760
            implicitHeight: 500
            minimumSize: Qt.size(680, 440)
            color: Theme.bg
            onClosed: phoneView.leave()
            PhoneView { id: phoneView; anchors.fill: parent; onClosed: Sharing.phone = null }
        }
    }

    Variants {
        id: sends
        model: Sharing.sends
        FloatingWindow {
            id: one
            required property var modelData
            property alias view: sendView
            title: "PrivOS Send"
            implicitWidth: 780
            implicitHeight: 460
            minimumSize: Qt.size(560, 400)
            color: Theme.bg
            onClosed: Sharing.ended(one.modelData.id)
            SendView { id: sendView; anchors.fill: parent; paths: one.modelData.paths; onClosed: Sharing.ended(one.modelData.id) }
        }
    }
}
