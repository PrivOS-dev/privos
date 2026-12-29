//@ pragma Env QS_NO_RELOAD_POPUP=1
import QtQuick
import Quickshell

// PrivOS shell: bar, notifications, application launcher, lock screen, power menu, Settings, Apps (Flatpak), Files (+ the Tor control centre in the Gateway desktop).
// Start it with `privos-shell`; the desktop session does that automatically.
ShellRoot {
    Variants {
        model: Quickshell.screens

        Scope {
            required property var modelData
            Bar { screen: modelData }
            // the Gateway desktop: the Tor control centre is what an empty workspace shows (on the main screen; the others show the wallpaper)
            LazyLoader {
                active: Role.gateway && modelData.name === Screens.mainName
                GatewayDesktop { screen: modelData }
            }
            // any other desktop: a summary of the system and a short help, while no window is open
            LazyLoader {
                active: !Role.gateway && modelData.name === Screens.mainName && (Prefs.get("showSummary", true) || Prefs.get("showHelp", true))
                DesktopCards { screen: modelData }
            }
        }
    }

    Notifications {}
    Osd {}
    MediaPanel {}
    CastPanel {}
    Shot {}
    Launcher {}
    Lock {}
    AppLockPrompt {}
    PowerMenu {}
    Settings {}
    Apps {}
    Files {}
    VaultCards {}
    ShareWindows {}
    Portal {}
    DisplayOverlay {}
    MonitorKeeper {}
    Idle {}
    Component.onCompleted: { NightLight.start(); Graphics.start(); Spoof.start(); AppUpdates.start(); MemoryNotice.start(); }
}
