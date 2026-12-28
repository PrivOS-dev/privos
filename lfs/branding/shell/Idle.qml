import QtQuick
import QtQml.Models
import Quickshell
import Quickshell.Wayland

// Locks the screen after the idle time chosen in Settings > Privacy (the Private session has no password, so no lock), and puts the
// computer to sleep after the idle time chosen in Settings > Power (the screens are locked first by privos-sleep-lock.service).
// The monitor is made anew whenever the time changes: an IdleMonitor whose `enabled` and `timeout` change together can keep
// the old timeout (found in the VM test), so the timeout is only ever given when it is created.
Scope {
    id: root

    readonly property real minutes: Prefs.get("autolock", 0)
    readonly property real sleepMinutes: Prefs.get("autosuspend", 0)

    Instantiator {
        model: !Role.priv && !Session.locked && root.minutes > 0 ? [Math.max(1, Math.round(root.minutes * 60))] : []

        delegate: IdleMonitor {
            required property int modelData
            enabled: true
            timeout: modelData
            respectInhibitors: true
            onIsIdleChanged: if (isIdle && !Role.priv) Session.locked = true
        }
    }

    Instantiator {
        model: Sys.canSuspend && root.sleepMinutes > 0 ? [Math.max(1, Math.round(root.sleepMinutes * 60))] : []

        delegate: IdleMonitor {
            required property int modelData
            enabled: true
            timeout: modelData
            respectInhibitors: true             // a video that is playing keeps the computer awake
            onIsIdleChanged: if (isIdle) Session.powerRequested("suspend")
        }
    }
}
