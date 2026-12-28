import QtQuick
import QtQuick.Layouts

// Newer versions of PrivOS: look, download, install, and the way back to the version before. And the browser and the apps, which get theirs by themselves.
ColumnLayout {
    id: page
    spacing: 14

    property string pending: ""             // "back" or "clean": waits for root's password
    readonly property var offer: Updates.now.newer === true ? Updates.offer : null
    readonly property bool loading: Updates.job === "get"
    readonly property bool ready: Updates.now.ready === true
    readonly property real have: Updates.now.have ?? 0

    // the page asks only while it is open
    Binding { target: Updates; property: "wanted"; value: Session.settingsOpen }

    SetCard {
        title: "PrivOS"
        SetRow {
            title: I18n.tr("This version")
            T { text: ((Updates.now.version ?? "") !== "" ? Updates.now.version + "   " : "") + I18n.tr("built %1").arg(Updates.day(Updates.build)); color: Theme.sub; visible: Updates.asked && Updates.access }
        }
        SetRow {
            visible: Updates.other > 0
            title: I18n.tr("The other version on the disk")
            hint: Updates.installed ? I18n.tr("It is new and starts the next time.") : Updates.now.other_next === true ? I18n.tr("It starts the next time.") : I18n.tr("The way back, should something be wrong with this one.")
            T { text: I18n.tr("built %1").arg(Updates.day(Updates.other)); color: Theme.sub }
        }
        RowLayout {
            visible: Updates.other > 0 && Updates.access
            Layout.alignment: Qt.AlignRight
            spacing: 8
            GwButton { visible: Updates.now.other_next !== true; label: I18n.tr("Start it next"); tint: Theme.accent; onClicked: { page.pending = "back"; ask.grab(); } }
            GwButton { label: I18n.tr("Delete it"); tint: Theme.amber; onClicked: { page.pending = "clean"; ask.grab(); } }
        }
        T {
            visible: page.pending !== ""
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: page.pending === "back" ? I18n.tr("The other version starts after the next restart, with the settings and passwords it had when it last ran. Your files are shared by both.")
                  : I18n.tr("Delete the other version: its room on the disk is free then, and there is no way back.")
        }
        RootPassword {
            id: ask
            visible: page.pending !== ""
            ready: !Updates.busy
            label: I18n.tr("OK")
            onDone: password => { Updates.run(page.pending, password); page.pending = ""; }
            onCancelled: page.pending = ""
        }
    }

    SetCard {
        title: I18n.tr("New version")
        T {
            visible: Updates.asked && !Updates.access
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.sub
            text: Updates.reasonOf("no-service", "")
        }
        T {
            visible: Updates.access && !Updates.possible
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.sub
            text: I18n.tr("This PrivOS was built without the address and the key of a project page: it cannot look for updates. A new image can still be put over it by hand: privos-update --help")
        }
        SetRow {
            visible: Updates.access && Updates.possible && !page.loading && !Updates.installed
            title: I18n.tr("Look for a new version")
            hint: (Updates.now.checked ?? 0) > 0 ? I18n.tr("Last time: %1").arg(Updates.day(Updates.now.checked)) : I18n.tr("Never looked yet.")
            GwButton { label: I18n.tr("Look now"); tint: Theme.accent; opacity: Updates.busy ? 0.4 : 1; onClicked: Updates.run("check") }
        }

        // ---- there is one
        SetRow {
            visible: page.offer !== null
            title: page.offer ? I18n.tr("Version %1").arg(page.offer.version) : ""
            hint: page.offer ? I18n.tr("built %1").arg(Updates.day(page.offer.build)) + ", " + Updates.mb(page.offer.size) : ""
            GwButton {
                visible: !page.ready && !page.loading
                label: page.have > 0 ? I18n.tr("Go on") : I18n.tr("Download")
                tint: Theme.accent
                opacity: Updates.busy ? 0.4 : 1
                onClicked: Updates.run("get")
            }
            GwButton { visible: page.loading; label: I18n.tr("Stop"); tint: Theme.amber; onClicked: Updates.run("stop") }
            GwButton { visible: !page.loading && page.have > 0; label: I18n.tr("Delete the file"); tint: Theme.amber; opacity: Updates.busy ? 0.4 : 1; onClicked: Updates.run("drop") }
        }
        Repeater {
            model: page.offer ? page.offer.notes : []
            T { required property string modelData; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; text: modelData; font.pixelSize: 12 }
        }
        Rectangle {
            visible: page.offer !== null && (page.loading || page.have > 0) && !page.ready
            Layout.fillWidth: true
            implicitHeight: 6
            color: Theme.line
            Rectangle { height: parent.height; width: parent.width * Math.min(1, page.have / Math.max(1, page.offer?.size ?? 1)); color: Theme.accent }
        }
        T {
            visible: page.offer !== null && (page.loading || page.have > 0) && !page.ready
            color: Theme.sub
            text: Updates.mb(page.have) + " / " + Updates.mb(page.offer?.size ?? 0) + (page.loading ? "   " + ((Updates.now.speed ?? 0) / 1e6).toFixed(1) + " MB/s" : "   " + I18n.tr("stopped"))
        }
        T { visible: page.offer !== null && Updates.trouble !== "" && !Updates.busy; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.red; text: Updates.trouble }
        T {
            visible: page.offer !== null && page.ready
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: I18n.tr("It is downloaded and complete. Installing keeps your accounts, files, apps and settings, and this version stays on the disk as a way back.")
        }
        RootPassword {
            visible: page.offer !== null && page.ready
            ready: !Updates.busy
            label: I18n.tr("Install")
            onDone: password => Updates.run("install", password)
        }

        // ---- it is on the disk
        T {
            visible: Updates.installed
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.green
            text: I18n.tr("The new version is installed. Restart the computer and log in: with the first login it is the one that starts from then on. If it does not come that far, switch the computer off and on again, and this version is back.")
        }
        GwButton { visible: Updates.installed; Layout.alignment: Qt.AlignRight; label: I18n.tr("Restart ..."); tint: Theme.accent; onClicked: Session.powerOpen = true }

        T {
            visible: Updates.busy || Updates.message !== ""
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Updates.busy ? Theme.amber : Updates.messageBad ? Theme.red : Theme.green
            text: Updates.busy ? Updates.busyWhat : Updates.message
        }
        Note { text: I18n.tr("For a new PrivOS you look yourself, here. Looking and downloading go through Tor, so the page of the project sees a Tor exit and not you. A new version is only accepted with the signature of the project.") }
    }

    SetNewApps {}
}
