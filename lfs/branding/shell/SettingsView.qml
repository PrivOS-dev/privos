import QtQuick
import QtQuick.Layouts

// The inside of the Settings window: the list of pages on the left, the chosen page on the right (SetDisplay.qml, ...).
// (A separate file so that the preview on the host can show it without a window.)
Item {
    id: view
    focus: true
    Keys.onEscapePressed: Session.settingsOpen = false

    readonly property var pages: [
        { id: "display",    title: I18n.tr("Displays"),               file: "SetDisplay.qml" },
        { id: "sound",      title: I18n.tr("Sound"),                  file: "SetSound.qml" },
        { id: "power",      title: I18n.tr("Power"),                  file: "SetPower.qml" },
        { id: "appearance", title: I18n.tr("Appearance"),             file: "SetAppearance.qml" },
        { id: "input",      title: I18n.tr("Keyboard and mouse"),     file: "SetInput.qml" },
        { id: "notify",     title: I18n.tr("Notifications"),          file: "SetNotify.qml" },
        { id: "privacy",    title: I18n.tr("Privacy and security"),   file: "SetPrivacy.qml" },
        { id: "spoof",      title: "Hardware Spoof",                  file: "SetSpoof.qml" },
        { id: "apps",       title: I18n.tr("Apps"),                   file: "SetApps.qml" },
        { id: "watch",      title: I18n.tr("Net watcher"),            file: "SetWatch.qml" },
        { id: "network",    title: I18n.tr("Network and Tor"),        file: "SetNetwork.qml" },
        { id: "vpn",        title: "VPN",                             file: "SetVpn.qml" },
        { id: "language",   title: I18n.tr("Language and time"),      file: "SetLanguage.qml" },
        { id: "updates",    title: I18n.tr("Updates"),                file: "SetUpdates.qml" },
        { id: "system",     title: I18n.tr("System"),                 file: "SetSystem.qml" },
        { id: "shortcuts",  title: I18n.tr("Shortcuts"),              file: "SetShortcuts.qml" }
    ]
    readonly property int index: {
        for (let i = 0; i < pages.length; ++i) if (pages[i].id === Session.settingsPage) return i;
        return 0;
    }

    // ---- the list of pages
    Rectangle {
        id: side
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: Math.min(220, parent.width * 0.28)
        color: Theme.bgAlt

        ColumnLayout {
            anchors { fill: parent; margins: 12 }
            spacing: 4

            T {
                text: I18n.tr("Settings")
                font.pixelSize: 17
                font.weight: Font.DemiBold
                Layout.margins: 6
                Layout.bottomMargin: 10
            }
            Repeater {
                model: view.pages
                Rectangle {
                    id: item
                    required property var modelData
                    required property int index
                    readonly property bool on: view.index === index
                    Layout.fillWidth: true
                    implicitHeight: Math.max(20, Math.min(34, (side.height - 64) / view.pages.length - 4))       // (a low screen: all of them fit)
                    radius: Theme.radius
                    color: on ? Theme.tint(0.26) : (area.containsMouse ? Theme.line : "transparent")
                    Behavior on color { ColorAnimation { duration: Theme.dur(120) } }
                    T {
                        anchors { left: parent.left; leftMargin: 12; right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter }
                        text: item.modelData.title
                        color: item.on ? Theme.text : Theme.sub
                        elide: Text.ElideRight
                    }
                    MouseArea {
                        id: area
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: Session.settingsPage = item.modelData.id
                    }
                }
            }
            Item { Layout.fillHeight: true }
        }
    }

    // ---- the page
    Item {
        anchors { left: side.right; right: parent.right; top: parent.top; bottom: parent.bottom }

        T {
            id: heading
            anchors { left: parent.left; leftMargin: 28; top: parent.top; topMargin: 18 }
            text: view.pages[view.index].title
            font.pixelSize: 20
            font.weight: Font.DemiBold
        }

        Flickable {
            id: flick
            anchors { left: parent.left; right: parent.right; top: heading.bottom; bottom: foot.visible ? foot.top : parent.bottom; topMargin: 14 }
            contentWidth: width
            contentHeight: page.item ? page.item.implicitHeight + 40 : 0
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            // a new page starts at the top
            Connections { target: Session; function onSettingsPageChanged() { flick.contentY = 0; } }

            Loader {
                id: page
                x: 28
                y: 0
                width: flick.width - 56
                source: view.pages[view.index].file

                // a new page fades in and rises a little
                Connections { target: Session; function onSettingsPageChanged() { pageIn.restart(); } }
                ParallelAnimation {
                    id: pageIn
                    NumberAnimation { target: page; property: "opacity"; from: 0; to: 1; duration: Theme.dur(200); easing.type: Easing.BezierSpline; easing.bezierCurve: Theme.easeOut }
                    NumberAnimation { target: page; property: "y"; from: 12; to: 0; duration: Theme.dur(260); easing.type: Easing.BezierSpline; easing.bezierCurve: Theme.easeOut }
                }
            }
        }
        // a page can ask for a bar with "Apply" and "Reset" at the bottom (footerVisible, footerBusy, footerText, footerApply(), footerReset())
        Rectangle {
            id: foot
            visible: page.item !== null && page.item.footerVisible === true
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 56
            color: Theme.bgAlt
            Rectangle { anchors { left: parent.left; right: parent.right; top: parent.top } height: 1; color: Theme.edge }
            RowLayout {
                anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
                spacing: 10
                GwButton {
                    label: I18n.tr("Apply")
                    tint: Theme.accent
                    opacity: foot.visible && !page.item.footerBusy ? 1 : 0.4
                    onClicked: if (foot.visible) page.item.footerApply()
                }
                GwButton {
                    label: I18n.tr("Reset")
                    tint: Theme.amber
                    opacity: foot.visible && !page.item.footerBusy ? 1 : 0.4
                    onClicked: if (foot.visible) page.item.footerReset()
                }
                T {
                    Layout.fillWidth: true
                    text: foot.visible ? page.item.footerText : ""
                    color: foot.visible && page.item.footerBusy ? Theme.amber : Theme.dim
                    font.pixelSize: 12
                }
            }
        }
        // scroll bar (the page can be taller than the window)
        Rectangle {
            visible: flick.contentHeight > flick.height
            anchors { right: parent.right; rightMargin: 6 }
            y: flick.y + flick.visibleArea.yPosition * flick.height
            width: 4
            height: Math.max(24, flick.visibleArea.heightRatio * flick.height)
            radius: Theme.radius
            color: Theme.line
        }
    }
}
