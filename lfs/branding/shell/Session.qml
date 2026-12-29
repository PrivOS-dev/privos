pragma Singleton
import QtQuick
import Quickshell

// Shared state of the shell (lock screen, launcher)
Singleton {
    property bool locked: false
    property bool launcherOpen: false
    property bool powerOpen: false
    property string shot: ""                 // the screenshot whose card is shown (Shot.qml)
    property string shotEdit: ""             // the picture that is open in the editor
    property bool musicOpen: false           // the music card (MediaPanel.qml)
    property bool castOpen: false            // the card that says who sees the screen (CastPanel.qml)
    property bool settingsOpen: false
    property bool appsOpen: false            // the Apps window (Apps.qml)
    property string appsPage: "discover"     // discover, installed, updates, downloads or sources
    property string appsApp: ""             // the id of the app whose page is shown ("" = the page above)
    property bool filesOpen: false           // the Files window (Files.qml)
    property string filesStart: ""           // the folder (or file) it should show when it opens ("" = home)
    property bool filesBusy: false           // it copies or moves something
    property string vaultPage: ""            // what it shows first instead: "files" (of the vault), "logins", "codes" or "notes"
    property bool typeOpen: false            // the card that types a login into a window (VaultCards.qml)
    property bool qrOpen: false              // the card with the QR codes on the screen
    property int choosing: 0                 // windows in which an app asks for a file (Portal.qml)
    property bool identify: false          // show every screen's number for a moment (Settings > Displays)
    property string settingsPage: "display"
    signal powerRequested(string action)   // "suspend", "poweroff", "reboot": PowerMenu.qml sends it to the power socket
}
