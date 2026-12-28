import QtQuick
import QtQuick.Layouts

// The list on the left of the Files window: the places in the open area, the vault, and the sticks and disks that can be taken out
Rectangle {
    id: side
    required property FilesStore store
    color: Theme.bgAlt

    function within(p) { return side.store.area === "open" && (side.store.path === p || side.store.path.indexOf(p + "/") === 0); }

    Flickable {
        id: fl
        anchors.fill: parent
        contentWidth: width
        contentHeight: col.implicitHeight + 24
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: col
            x: 12
            y: 12
            width: fl.width - 24
            spacing: 2

            T {
                text: I18n.tr("Files")
                font.pixelSize: 17
                font.weight: Font.DemiBold
                Layout.margins: 6
                Layout.bottomMargin: 10
            }

            T { text: I18n.tr("OPEN"); color: Theme.dim; font.pixelSize: 10; font.weight: Font.DemiBold; Layout.leftMargin: 10; Layout.topMargin: 4; Layout.bottomMargin: 2 }
            FilesSideItem {
                icon: FilesText.placeIcon("home")
                label: I18n.tr("Home")
                on: side.store.area === "open" && side.store.path === side.store.home
                onClicked: side.store.go("open", side.store.home)
            }
            Repeater {
                model: side.store.folders
                FilesSideItem {
                    required property var modelData
                    icon: FilesText.placeIcon(modelData.id)
                    label: FilesText.placeName(modelData.id)
                    on: side.within(modelData.path)
                    onClicked: side.store.go("open", modelData.path)
                }
            }

            T { visible: side.store.pick === null; text: I18n.tr("VAULT"); color: Theme.dim; font.pixelSize: 10; font.weight: Font.DemiBold; Layout.leftMargin: 10; Layout.topMargin: 12; Layout.bottomMargin: 2 }
            FilesSideItem {
                visible: side.store.pick === null              // (an app gets files, the vault is no place it could see)
                icon: side.store.vaultOpen ? FilesText.iconUnlock : FilesText.iconLock
                iconColor: side.store.vaultOpen ? Theme.green : Theme.sub
                label: I18n.tr("Vault")
                tag: side.store.vaultState === "open" ? I18n.tr("open") : side.store.vaultState === "none" ? I18n.tr("not made yet") : side.store.vaultState === "locked" ? I18n.tr("locked") : ""
                on: side.store.area === "vault" && side.store.page === ""
                onClicked: side.store.goVault()
            }
            Repeater {
                model: side.store.pick === null && side.store.vaultState !== "none" ? ["logins", "codes", "notes"] : []
                FilesSideItem {
                    required property string modelData
                    Layout.leftMargin: 14
                    icon: FilesText.pageIcon(modelData)
                    label: FilesText.pageName(modelData)
                    on: side.store.area === "vault" && side.store.page === modelData
                    onClicked: side.store.goPage(modelData)
                }
            }
            FilesSideItem {
                visible: side.store.vaultOpen
                icon: FilesText.iconLock
                label: I18n.tr("Lock now")
                onClicked: side.store.lockVault(I18n.tr("The vault is locked."))
            }

            T { text: I18n.tr("DEVICES"); color: Theme.dim; font.pixelSize: 10; font.weight: Font.DemiBold; Layout.leftMargin: 10; Layout.topMargin: 12; Layout.bottomMargin: 2 }
            Repeater {
                model: side.store.devices
                FilesSideItem {
                    required property var modelData
                    icon: FilesText.iconUsb
                    label: modelData.name
                    tag: modelData.mounted ? FilesText.size(modelData.size) : I18n.tr("not mounted")
                    dimmed: !modelData.mounted
                    on: modelData.mounted && side.within(modelData.path)
                    onClicked: {
                        if (modelData.mounted) side.store.go("open", modelData.path);
                        else side.store.notify(I18n.tr("This stick is not mounted. Mounting needs rights that this window does not have, so it cannot do that for you yet."), "");
                    }
                }
            }
            T {
                visible: side.store.devices.length === 0
                Layout.fillWidth: true
                Layout.leftMargin: 10
                Layout.rightMargin: 6
                text: I18n.tr("No sticks or removable disks found.")
                color: Theme.dim
                font.pixelSize: 11
                wrapMode: Text.Wrap
            }

            T {
                visible: side.store.vaultPath !== "" && side.store.pick === null
                Layout.fillWidth: true
                Layout.leftMargin: 10
                Layout.rightMargin: 6
                Layout.topMargin: 16
                text: I18n.tr("The vault is stored in %1").arg(side.store.tilde(side.store.vaultPath).replace(/\//g, "/\u200b"))
                color: Theme.dim
                font.pixelSize: 10
                wrapMode: Text.Wrap
            }
        }
    }
}
