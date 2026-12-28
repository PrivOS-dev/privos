import QtQuick
import QtQuick.Layouts

// Settings > Updates > Browser and apps: they get their new versions by themselves
SetCard {
    id: card
    title: I18n.tr("Browser and apps")
    readonly property var zen: AppUpdates.zen
    readonly property var apps: AppUpdates.apps

    SetRow {
        title: I18n.tr("New versions come by themselves")
        hint: I18n.tr("PrivOS looks once a day, through Tor. An app whose new version wants to do more than the one you have waits for your yes.")
        SetSwitch { enabled: AppUpdates.may; checked: AppUpdates.on; onToggled: v => AppUpdates.ask({ do: "auto", on: v }) }
    }

    // ---- the browser
    SetRow {
        visible: AppUpdates.known
        title: I18n.tr("Browser: %1").arg(AppUpdates.name(card.zen.version ?? ""))
        hint: AppUpdates.job === "look" ? I18n.tr("Looking ...")
            : AppUpdates.job === "get" ? I18n.tr("%1 is being loaded.").arg(AppUpdates.name(card.zen.next))
            : AppUpdates.job === "check" ? I18n.tr("%1 is being tried, with the settings of PrivOS.").arg(AppUpdates.name(card.zen.next))
            : (card.zen.waiting ?? "") !== "" ? I18n.tr("%1 is ready. Close the browser and start it again to use it.").arg(AppUpdates.name(card.zen.waiting))
            : (card.zen.looked ?? 0) > 0 ? I18n.tr("Last time: %1").arg(Updates.day(card.zen.looked)) : I18n.tr("Never looked yet.")
        GwButton {
            visible: AppUpdates.may && (card.zen.left ?? "") !== ""
            label: I18n.tr("Use %1 again").arg(card.zen.left ?? "")
            tint: Theme.accent
            onClicked: AppUpdates.ask({ do: "forward" })
        }
        GwButton {
            visible: AppUpdates.may && (card.zen.before ?? "") !== ""
            label: I18n.tr("Back to %1").arg(card.zen.before ?? "")
            tint: Theme.amber
            onClicked: AppUpdates.ask({ do: "back" })
        }
    }
    Rectangle {
        visible: AppUpdates.job === "get"
        Layout.fillWidth: true
        implicitHeight: 6
        color: Theme.line
        Rectangle { height: parent.height; width: parent.width * Math.min(1, (card.zen.have ?? 0) / Math.max(1, card.zen.size ?? 1)); color: Theme.accent }
    }
    T {
        visible: AppUpdates.job === "get" && (card.zen.size ?? 0) > 0
        color: Theme.sub
        text: Updates.mb(card.zen.have ?? 0) + " / " + Updates.mb(card.zen.size ?? 0) + "   " + ((card.zen.speed ?? 0) / 1e6).toFixed(1) + " MB/s"
    }
    T { visible: AppUpdates.refused !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.amber; text: AppUpdates.refused }
    T { visible: AppUpdates.trouble !== "" && AppUpdates.job === ""; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.amber; text: AppUpdates.trouble }

    // ---- the apps
    SetRow {
        visible: AppUpdates.may
        title: I18n.tr("Apps from PrivOS Apps")
        hint: ((card.apps.ok ?? 0) > 0 ? I18n.tr("Last time: %1").arg(Updates.day(card.apps.ok)) : I18n.tr("Never looked yet."))
            + ((card.apps.names ?? []).length > 0 ? "\n" + I18n.tr("Updated on %1: %2").arg(Updates.day(card.apps.updated)).arg(card.apps.names.join(", ")) : "")
        GwButton { label: AppUpdates.working ? I18n.tr("Looking ...") : I18n.tr("Look now"); tint: Theme.accent; opacity: AppUpdates.working ? 0.4 : 1; onClicked: AppUpdates.look() }
    }
    SetRow {
        visible: AppUpdates.may && AppUpdates.held.length > 0
        title: I18n.tr("Waiting for your yes: %1").arg(AppUpdates.held.map(h => h.name).join(", "))
        hint: I18n.tr("The new version wants to do more than the one you have.")
        GwButton { label: I18n.tr("Show"); tint: Theme.accent; onClicked: { Session.appsApp = ""; Session.appsPage = "updates"; Session.appsOpen = true; } }
    }
    T {
        visible: AppUpdates.may && (card.apps.error ?? "") !== "" && !AppUpdates.working
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Theme.amber
        text: I18n.tr("Not every app could be updated. PrivOS tries again later.") + " (" + card.apps.error + ")"
    }
    T { visible: AppUpdates.message !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.red; text: AppUpdates.message }
    Note { text: I18n.tr("For the browser PrivOS asks GitHub, for the apps the sources you have added. They see a Tor exit and not you. The makers of Zen do not sign their files: PrivOS compares the checksum that GitHub shows, and tries every new version before it is used.") }
}
