pragma Singleton
import QtQuick
import Quickshell

// What comes in and goes out through a window that has to stay open for it: photos from the phone (PhoneView.qml) and files for a friend over Tor
// (SendView.qml). The programs behind them are started by the windows (branding/share); this only knows which windows there are.
Singleton {
    id: root

    readonly property bool possible: !Role.priv && !Role.gateway           // (the Private session may not open a door, and the Gateway desktop is not for files)
    property var phone: null                  // { area: "open" or "vault", path }: where the photos go
    property var sends: []                    // { id, paths }: one window each
    property int count: 0
    readonly property bool busy: phone !== null || sends.length > 0
    readonly property int most: 4

    readonly property string iconPhone: FilesText.g(0xF011C)
    readonly property string iconSend: FilesText.g(0xF048A)
    readonly property string iconShare: FilesText.g(0xF0497)
    readonly property string iconDone: FilesText.g(0xF012C)
    readonly property string iconBroken: FilesText.g(0xF0156)

    function home() { return Quickshell.env("HOME") ?? "/"; }

    // photos from the phone. "" = the folder Pictures
    function askPhone(area, path) {
        if (!root.possible) return;
        let to = path !== "" ? path : root.home() + "/Pictures";
        if (area === "open" && (to === "/" || to === root.home())) to = root.home() + "/Pictures";           // (a program that may write into the whole home folder would be no box)
        const open = root.phone !== null;
        if (!open || path !== "") root.phone = { area: area, path: to };                                    // (it is open already, and somebody only looks for it: as it is)
        if (open) front();
    }
    function send(paths) {
        if (!root.possible || paths.length === 0) return;
        if (root.sends.length >= root.most) { front(); return; }
        root.sends = root.sends.concat([{ id: ++root.count, paths: paths }]);
    }
    function ended(id) { root.sends = root.sends.filter(s => s.id !== id); }
    function front() { Start.front("title:^PrivOS (Phone|Send)$"); }

    // a file that has arrived, in the Files window
    function show(area, path) {
        if (area === "vault") {
            const at = Vault.store.parentOf(path);
            if (Session.filesOpen) Vault.store.go("vault", at, true, path);
            else { Session.vaultPage = "files"; Session.filesOpen = true; }
        } else if (Session.filesOpen) Vault.store.showPath(path);
        else { Session.filesStart = path; Session.filesOpen = true; }
        Start.front("title:^PrivOS Files$");
    }

    function reason(why) {
        switch (why) {
        case "gateway": return I18n.tr("This does not work behind a Tor gateway VM.");
        case "no-network": return I18n.tr("This PC is not in a Wi-Fi or another local network.");
        case "no-tor": return I18n.tr("Tor is not running.");
        case "firewall": return I18n.tr("The firewall did not take the rule. Nothing was opened.");
        case "gone": return I18n.tr("The network has changed.");
        case "many": return I18n.tr("These are too many files. Pack them into an archive first.");
        case "unreadable": return I18n.tr("One of the files cannot be read.");
        case "idle": return I18n.tr("Nothing came for a while, so the door was closed.");
        case "vault": return I18n.tr("The vault was locked.");
        case "closed": return "";
        default: return I18n.tr("Something went wrong.");
        }
    }
}
