pragma Singleton
import QtQuick
import Quickshell

// Words and pictures of the Files window that are made from data: sizes, dates, the picture for a kind of file, the text for an error code.
Singleton {
    function g(cp) { return String.fromCodePoint(cp); }

    // Nerd Font (Material Design Icons) glyphs
    readonly property string iconBack: g(0xF004D)
    readonly property string iconForward: g(0xF0054)
    readonly property string iconUp: g(0xF005D)
    readonly property string iconRefresh: g(0xF0450)
    readonly property string iconHome: g(0xF02DC)
    readonly property string iconDownload: g(0xF01DA)
    readonly property string iconMusic: g(0xF075A)
    readonly property string iconVideo: g(0xF0381)
    readonly property string iconImage: g(0xF02E9)
    readonly property string iconDesktop: g(0xF0379)
    readonly property string iconDocs: g(0xF0219)
    readonly property string iconFolder: g(0xF024B)
    readonly property string iconFolderPlus: g(0xF0257)
    readonly property string iconFile: g(0xF0214)
    readonly property string iconLock: g(0xF033E)
    readonly property string iconUnlock: g(0xF033F)
    readonly property string iconUsb: g(0xF0553)
    readonly property string iconDisk: g(0xF02CA)
    readonly property string iconSearch: g(0xF0349)
    readonly property string iconClose: g(0xF0156)
    readonly property string iconDelete: g(0xF01B4)
    readonly property string iconCopy: g(0xF018F)
    readonly property string iconCut: g(0xF0190)
    readonly property string iconPaste: g(0xF0192)
    readonly property string iconRename: g(0xF03EB)
    readonly property string iconEye: g(0xF0208)
    readonly property string iconEyeOff: g(0xF0209)
    readonly property string iconOpen: g(0xF03CC)
    readonly property string iconKey: g(0xF0306)
    readonly property string iconLink: g(0xF0337)
    readonly property string iconArchive: g(0xF05C4)
    readonly property string iconText: g(0xF021A)
    readonly property string iconSortUp: g(0xF005D)
    readonly property string iconSortDown: g(0xF0045)

    // the pages of the vault
    function pageName(page) { return page === "logins" ? I18n.tr("Passwords") : page === "codes" ? I18n.tr("2FA codes") : page === "notes" ? I18n.tr("Notes") : I18n.tr("Vault"); }
    function pageIcon(page) { return page === "logins" ? iconKey : page === "codes" ? g(0xF0483) : iconText; }

    // sizes the way the Apps window shows them (decimal units)
    function size(n) {
        if (n === undefined || n < 0) return "";
        if (n >= 1e9) return (n / 1e9).toFixed(1) + " GB";
        if (n >= 1e6) return (n / 1e6).toFixed(1) + " MB";
        if (n >= 1e3) return Math.round(n / 1e3) + " kB";
        return n + " B";
    }

    function date(ts) {
        if (!ts) return "";
        const d = new Date(ts * 1000), now = new Date();
        if (d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate())
            return Qt.formatTime(d, "HH:mm");
        const de = I18n.lang === "de";
        return d.toLocaleDateString(Qt.locale(de ? "de_DE" : "en_GB"), (de ? "d. MMM" : "d MMM") + (d.getFullYear() === now.getFullYear() ? "" : " yyyy"));
    }

    function ext(name) {
        const i = name.lastIndexOf(".");
        return i > 0 ? name.substring(i + 1).toLowerCase() : "";
    }

    readonly property var imageExt: ["png", "jpg", "jpeg", "gif", "bmp", "webp", "svg"]
    readonly property var audioExt: ["mp3", "ogg", "oga", "opus", "flac", "wav", "m4a", "aac"]
    readonly property var videoExt: ["mp4", "mkv", "webm", "avi", "mov", "m4v"]
    readonly property var archiveExt: ["zip", "tar", "gz", "xz", "zst", "bz2", "7z", "rar", "tgz"]
    readonly property var textExt: ["txt", "md", "log", "csv", "json", "xml", "ini", "conf", "yml", "yaml", "toml", "pdf", "odt", "doc", "docx"]

    function icon(e) {
        if (e.kind === "dir") return iconFolder;
        const x = ext(e.name);
        if (imageExt.indexOf(x) >= 0) return iconImage;
        if (audioExt.indexOf(x) >= 0) return iconMusic;
        if (videoExt.indexOf(x) >= 0) return iconVideo;
        if (archiveExt.indexOf(x) >= 0) return iconArchive;
        if (textExt.indexOf(x) >= 0) return iconText;
        return iconFile;
    }

    function kind(e) {
        if (e.kind === "dir") return e.link ? I18n.tr("Link to a folder") : I18n.tr("Folder");
        if (e.kind === "special") return I18n.tr("Special file");
        if (e.link) return I18n.tr("Link");
        const x = ext(e.name);
        if (imageExt.indexOf(x) >= 0) return I18n.tr("Picture");
        if (audioExt.indexOf(x) >= 0) return I18n.tr("Sound");
        if (videoExt.indexOf(x) >= 0) return I18n.tr("Video");
        if (archiveExt.indexOf(x) >= 0) return I18n.tr("Archive");
        if (textExt.indexOf(x) >= 0) return I18n.tr("Document");
        return I18n.tr("File");
    }

    // the name of a standard folder in the list on the left
    function placeName(id) {
        switch (id) {
        case "home": return I18n.tr("Home");
        case "desktop": return I18n.tr("Desktop");
        case "documents": return I18n.tr("Documents");
        case "downloads": return I18n.tr("Downloads");
        case "music": return I18n.tr("Music");
        case "pictures": return I18n.tr("Pictures");
        case "videos": return I18n.tr("Videos");
        default: return id;
        }
    }
    function placeIcon(id) {
        switch (id) {
        case "home": return iconHome;
        case "desktop": return iconDesktop;
        case "documents": return iconDocs;
        case "downloads": return iconDownload;
        case "music": return iconMusic;
        case "pictures": return iconImage;
        case "videos": return iconVideo;
        default: return iconFolder;
        }
    }

    // an error of the helper (a code, and its English text as a last resort) -> a sentence
    function error(d) {
        const code = d && d.code ? d.code : "";
        switch (code) {
        case "locked": return I18n.tr("The vault is locked.");
        case "novault": return I18n.tr("There is no vault yet.");
        case "wrongpassword": return I18n.tr("Wrong password.");
        case "short": return I18n.tr("The password needs at least 8 characters.");
        case "busy": return I18n.tr("The vault is open in another program. Close it there first.");
        case "damaged": return I18n.tr("The vault is damaged or was changed from outside. Nothing was opened.");
        case "crypto": return I18n.tr("This computer has no encryption library for the vault.");
        case "notfound": return I18n.tr("That is not there any more.");
        case "exists": return I18n.tr("Something with that name is there already.");
        case "denied": return I18n.tr("You are not allowed to do that here.");
        case "nospace": return I18n.tr("There is not enough free space.");
        case "readonly": return I18n.tr("This place is read-only.");
        case "invalid": return I18n.tr("That is not possible (or the name is not allowed).");
        case "protected": return I18n.tr("That is the folder of the vault. Work with it from inside the vault.");
        case "toolarge": return I18n.tr("That file is too large.");
        case "noopener": return I18n.tr("No program is set up to open this kind of file.");
        case "notmp": return I18n.tr("There is no private place in memory for a plain copy.");
        case "notempty": return I18n.tr("That folder is not empty.");
        case "notdir": return I18n.tr("That is not a folder.");
        case "isdir": return I18n.tr("That is a folder.");
        case "verify": return I18n.tr("The copy did not match the original and was removed.");
        case "changed": return I18n.tr("The file changed while it was being copied.");
        case "cancelled": return I18n.tr("Cancelled.");
        case "codekey": return I18n.tr("That is no key for 2FA codes: it has only the letters A to Z and the digits 2 to 7.");
        case "codeshort": return I18n.tr("A part of this key is missing.");
        case "codekind": return I18n.tr("This is a kind of 2FA code that PrivOS cannot make.");
        case "nocode": return I18n.tr("That is no QR code for 2FA.");
        case "nocsv": return I18n.tr("That is no list of passwords. It has to be a CSV file with a first line like “name, url, username, password”.");
        case "listbad": return I18n.tr("This list in the vault cannot be read. Nothing is written over it: a copy from before the last change is next to it, in the hidden folder .privos of the vault.");
        case "notitle": return I18n.tr("It needs a name.");
        case "notename": return I18n.tr("A note cannot have this name.");
        case "noscreen": return I18n.tr("The screen cannot be read.");
        case "notype": return I18n.tr("It could not be typed.");
        case "nocopy": return I18n.tr("It could not be copied.");
        case "exited":
        case "timeout": return I18n.tr("The helper of the Files window stopped.");
        default: return I18n.tr("Something went wrong.");
        }
    }
}
