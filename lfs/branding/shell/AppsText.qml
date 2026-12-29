pragma Singleton
import QtQuick
import Quickshell

// Words of the Apps window that are made from data: sizes, categories, and what an app may do, said in plain language.
Singleton {
    // sizes the way flatpak prints them (decimal units: 8.8 MB)
    function size(n) {
        if (!n || n <= 0) return "";
        if (n >= 1e9) return (n / 1e9).toFixed(1) + " GB";
        if (n >= 1e6) return (n / 1e6).toFixed(1) + " MB";
        if (n >= 1e3) return Math.round(n / 1e3) + " kB";
        return n + " B";
    }

    // counted texts: "1 app" and "5 apps" are two texts (so German gets "1 App" and "5 Apps" as well, and nothing says "1 apps")
    function apps(n) { return n === 1 ? I18n.tr("1 app") : I18n.tr("%1 apps").arg(n); }
    function appsOnDisk(n, bytes) { return n === 1 ? I18n.tr("1 app, %1 on disk").arg(size(bytes)) : I18n.tr("%1 apps, %2 on disk").arg(n).arg(size(bytes)); }
    function updatesToDownload(n, bytes) { return n === 1 ? I18n.tr("1 update, %1 to download").arg(size(bytes)) : I18n.tr("%1 updates, %2 to download").arg(n).arg(size(bytes)); }

    function ago(ts) {
        const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
        if (s < 90) return I18n.tr("just now");
        if (s < 5400) return I18n.tr("%1 min ago").arg(Math.round(s / 60));
        if (s < 129600) return I18n.tr("%1 h ago").arg(Math.round(s / 3600));
        return I18n.tr("%1 days ago").arg(Math.round(s / 86400));
    }

    function categoryName(c) {
        switch (c) {
        case "AudioVideo": return I18n.tr("Audio and video");
        case "Audio": return I18n.tr("Audio");
        case "Video": return I18n.tr("Video");
        case "Development": return I18n.tr("Development");
        case "Education": return I18n.tr("Education");
        case "Game": return I18n.tr("Games");
        case "Graphics": return I18n.tr("Graphics");
        case "Network": return I18n.tr("Network");
        case "Office": return I18n.tr("Office");
        case "Science": return I18n.tr("Science");
        case "System": return I18n.tr("System");
        case "Settings": return I18n.tr("Settings");
        case "Utility": return I18n.tr("Utilities");
        default: return c;
        }
    }

    // how much an app is allowed to reach: low, medium, high, critical (the list is sorted worst first by the helper)
    function levelName(level) {
        return level === "critical" ? I18n.tr("Very high") : level === "high" ? I18n.tr("High") : level === "medium" ? I18n.tr("Medium") : I18n.tr("Low");
    }
    function levelColor(level) {
        return level === "critical" ? Theme.red : level === "high" ? Theme.amber : level === "medium" ? Theme.soft : Theme.dim;
    }
    function levelSummary(level) {
        if (level === "critical") return I18n.tr("Very high: this app can reach all your files or leave its sandbox. Install it only if you trust who made it.");
        if (level === "high") return I18n.tr("High: this app can reach a lot of your data or of your desktop. Read the list below.");
        if (level === "medium") return I18n.tr("Medium: this app may use some features of your computer, listed below.");
        return I18n.tr("Low: nothing beyond showing its window and using the graphics card.");
    }

    function folder(name) {
        const head = name.split("/")[0];
        const rest = name.substring(head.length);
        const names = {
            "xdg-desktop": I18n.tr("Desktop"), "xdg-documents": I18n.tr("Documents"), "xdg-download": I18n.tr("Downloads"),
            "xdg-music": I18n.tr("Music"), "xdg-pictures": I18n.tr("Pictures"), "xdg-public-share": I18n.tr("Public"),
            "xdg-templates": I18n.tr("Templates"), "xdg-videos": I18n.tr("Videos")
        };
        return (names[head] ?? head) + rest;
    }

    // one entry of the helper's permission list -> a sentence
    function perm(p) {
        const ro = p.mode === "ro";
        switch (p.id) {
        case "network": return I18n.tr("Can use the network (on PrivOS through Tor)");
        case "ipc": return I18n.tr("Shares memory with your other programs (faster drawing)");
        case "x11": return p.mode === "only" ? I18n.tr("Shows its windows only with the old X11 system, which PrivOS does not have: it will probably not start")
                                             : I18n.tr("Knows the old X11 system, too. PrivOS does not have it, so this opens nothing");
        case "x11-fallback": return I18n.tr("Uses X11 only when Wayland is missing");
        case "wayland": return I18n.tr("Shows its windows on the desktop");
        case "audio": return I18n.tr("Can play sound and listen to the microphone");
        case "pipewire": return I18n.tr("Can also reach the sound system directly: play sound, listen to the microphone and to other programs");
        case "gpu": return I18n.tr("Can use the graphics card");
        case "devices-all": return I18n.tr("Can use all devices: cameras, USB, drives and more");
        case "kvm": return I18n.tr("Can use virtual machine acceleration (KVM)");
        case "usb": return I18n.tr("Can use USB devices");
        case "input": return I18n.tr("Can read input devices such as game controllers");
        case "shm": return I18n.tr("Can use shared memory");
        case "devel": return I18n.tr("Developer features: can debug other programs and use extra system calls");
        case "multiarch": return I18n.tr("Can run 32-bit programs");
        case "bluetooth": return I18n.tr("Can use Bluetooth");
        case "canbus": return I18n.tr("Can use the CAN bus (cars, machines)");
        case "session-bus": return I18n.tr("Can talk to ALL programs on your desktop's message bus, without limits");
        case "system-bus": return I18n.tr("Can talk to ALL services on the system's message bus");
        case "ssh-auth": return I18n.tr("Can use your SSH keys without asking");
        case "gpg-agent": return I18n.tr("Can use your GPG keys");
        case "print": return I18n.tr("Can print");
        case "smartcard": return I18n.tr("Can use smart cards");
        case "escape": return I18n.tr("Can start any program OUTSIDE its sandbox: as good as no sandbox at all");
        case "secrets": return I18n.tr("Can read the passwords and secrets other programs saved in your keyring");
        case "permission-store": return I18n.tr("Can change what other apps may do through portals");
        case "bus-talk": return I18n.tr("Can talk to the service %1").arg(p.arg);
        case "system-bus-name": return I18n.tr("Can talk to the system service %1").arg(p.arg);
        case "fs-host": return ro ? I18n.tr("Can read ALL files on the computer") : I18n.tr("Can read and change ALL files on the computer");
        case "fs-home": return ro ? I18n.tr("Can read ALL files in your home folder") : I18n.tr("Can read and change ALL files in your home folder");
        case "fs-host-os": return I18n.tr("Can read the system's programs and libraries");
        case "fs-host-etc": return I18n.tr("Can read the computer's configuration files (/etc)");
        case "fs-xdg": return ro ? I18n.tr("Can read files in your %1 folder").arg(folder(p.arg)) : I18n.tr("Can read and change files in your %1 folder").arg(folder(p.arg));
        case "fs-path": return ro ? I18n.tr("Can read files in %1").arg(p.arg) : I18n.tr("Can read and change files in %1").arg(p.arg);
        default: return I18n.tr("Another permission: %1").arg(p.arg !== "" ? p.arg : p.id);
        }
    }

    // the name of a state of a download
    function jobState(j) {
        switch (j.state) {
        case "queued": return I18n.tr("waiting");
        case "starting": return I18n.tr("starting");
        case "running": return j.percent > 0 ? I18n.tr("%1 %").arg(j.percent) : I18n.tr("working");
        case "paused": return I18n.tr("paused");
        case "done": return I18n.tr("done");
        case "failed": return I18n.tr("failed");
        case "cancelled": return I18n.tr("cancelled");
        default: return j.state;
        }
    }
    function jobKind(k) {
        return k === "install" ? I18n.tr("Install") : k === "update" ? I18n.tr("Update") : k === "uninstall" ? I18n.tr("Remove")
             : k === "unused" ? I18n.tr("Clean up") : k === "catalog" ? I18n.tr("List of apps") : k;
    }
}
